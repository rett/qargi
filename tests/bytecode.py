"""The bytecode cache of a suite run: `python3 -I -B tests/bytecode.py SRC DIR` makes DIR and fills it with the compiled form of every python
module of SRC/lib and of the modules of the host's python they use. tests/run.sh makes one per run, in its own temporary directory, and names it
to the steps in QARGI_TEST_PYC; tests/hermetic.sh and tests/hermetic.py read it. Without it every python3 a test starts compiles the modules of
lib/ it imports again, because the tests' python3 writes no bytecode into the checkout.

    DIR/lib/...       the compiled lib/ (the same names below it, without __pycache__), for the checkout and for a copy of the tool
    DIR/std/PATH/...  the compiled modules of the host's python, each under the path of its source
    DIR/py            a virtual environment of the host's python whose start-up (START) makes python read DIR: the python3 of the tests

Every file is checked by hash (PEP 552, checked-hash): python compares the hash of the source with the one in the file at each import, whatever the
modification times say, and compiles the source when they differ. So an edited source, in the checkout or in a copy, is never run from an old file.
The hash covers the source, not the code beside it, so the files must not change once they are made: everything in DIR is read-only, and tests/run.sh
compares the state of DIR before and after every step.
A virtual environment, and not an option, tells python of DIR: so it holds for the scripts that lib/agent.sh knows by their command line, for a child
started with sys.executable, and for every copy of the tool, whose modules START finds by their place below a directory lib.
The modules of the host's python are here because python looks for all bytecode below the one directory it is given (sys.pycache_prefix) and no longer
beside the source: the names that lib/, bin/ and tests/ import are imported once, and what that loads is compiled.
"""
import concurrent.futures
import contextlib
import importlib
import importlib.util
import io
import os
import py_compile
import re
import site
import subprocess
import sys
import warnings

SOURCES = ("lib", "bin", "tests")
IMPORT = re.compile(r"\b(?:import|from)\s+([A-Za-z_][\w.]*(?:\s+as\s+\w+)?(?:\s*,\s*[A-Za-z_][\w.]*(?:\s+as\s+\w+)?)*)")
# imported by name only: they act when imported (a browser, a text) or need a display
SKIP = {"antigravity", "this", "idlelib", "turtle", "turtledemo", "tkinter", "__main__"}
ALWAYS = ("runpy", "json.tool", "yaml")   # started with -m, or no module of the standard library


# run by site at every start of DIR/py/bin/python3 (also under -I, not under -S)
START = '''"""tests/bytecode.py wrote this file."""
import sys
import _frozen_importlib_external as external
CACHE = %r
sys.pycache_prefix = CACHE + "/std"
sys.path += [p for p in %r if p not in sys.path]   # yaml; without the .pth files there, which cost at each start
plain = external.cache_from_source


def cache_from_source(path, debug_override=None, *, optimization=None):
    cached = plain(path, debug_override, optimization=optimization)
    _, lib, rel = path.rpartition("/lib/")
    if lib:
        ours = CACHE + "/lib/" + rel.rpartition("/")[0] + "/" + cached.rpartition("/")[2]
        if external._path_isfile(ours):
            return ours
    return cached


external.cache_from_source = cache_from_source
'''


def make_python(dest):
    """DIR/py; raises when its python3 does not start, or does not read DIR."""
    real = os.path.realpath(getattr(sys, "_base_executable", None) or sys.executable)
    py = os.path.join(dest, "py")
    packages = os.path.join(py, "lib", "python%d.%d" % sys.version_info[:2], "site-packages")
    os.makedirs(packages)
    os.mkdir(os.path.join(py, "bin"))
    os.symlink(real, os.path.join(py, "bin", "python3"))
    with open(os.path.join(py, "pyvenv.cfg"), "w") as f:
        f.write("home = %s\ninclude-system-site-packages = false\nversion = %d.%d.%d\n" % (os.path.dirname(real), *sys.version_info[:3]))
    start = os.path.join(packages, "_qargi_bytecode.py")
    with open(start, "w") as f:
        f.write(START % (dest, [os.path.realpath(p) for p in site.getsitepackages() if os.path.isdir(p)]))
    with open(os.path.join(packages, "qargi.pth"), "w") as f:
        f.write("import _qargi_bytecode\n")
    py_compile.compile(start, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
    r = subprocess.run([os.path.join(py, "bin", "python3"), "-I", "-B", "-c", "import sys, %s; print(sys.pycache_prefix)" % ("yaml" if importlib.util.find_spec("yaml") else "os")], capture_output=True, text=True)
    if r.stdout != dest + "/std\n":
        raise OSError("the python3 of the cache does not read it: " + (r.stderr or r.stdout).strip()[-300:])


def imported_names(src):
    """The dotted names after an import in the text of the files of SOURCES (python files, and the programs inside shell files), as far as they
    are modules of the standard library. A name too many costs its compilation, one too few the speed of its import."""
    names = set(ALWAYS)
    for top in SOURCES:
        for base, dirs, files in os.walk(os.path.join(src, top)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                try:
                    with open(os.path.join(base, name), encoding="utf-8") as f:
                        text = f.read()
                except (OSError, UnicodeDecodeError):
                    continue
                for group in IMPORT.findall(text):
                    names.update(part.split()[0] for part in group.split(","))
    names = {n for n in names if n.split(".")[-1] != "__main__"}   # a program: it runs when imported
    return sorted(n for n in names if n in ALWAYS or (n.split(".")[0] in sys.stdlib_module_names and n.split(".")[0] not in SKIP))


def host_modules(src):
    """The source files of the host's python that an import of imported_names loads."""
    with contextlib.redirect_stdout(io.StringIO()):
        for name in imported_names(src):
            try:
                importlib.import_module(name)
            except (Exception, SystemExit):   # a name that is no module here (from X import Y, a sample in a test), or a program: python says so where it is used
                continue
    own = os.path.abspath(__file__)
    files = {getattr(getattr(m, "__spec__", None), "origin", None) or getattr(m, "__file__", None) for m in list(sys.modules.values())}
    return sorted(f for f in files if isinstance(f, str) and f.endswith(".py") and os.path.isabs(f) and f != own)


def lib_modules(src):
    lib = os.path.join(src, "lib")
    return sorted(os.path.join(base, n) for base, dirs, files in os.walk(lib) for n in files if n.endswith(".py") and not os.path.islink(os.path.join(base, n)))


def compile_one(job):
    source, directory = job
    cached = os.path.join(directory, os.path.basename(importlib.util.cache_from_source(source, optimization="")))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)   # python warns only when it compiles: a source it warns about is not cached, so every start says it
            py_compile.compile(source, cfile=cached, dfile=source, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
    except (py_compile.PyCompileError, OSError, ValueError):   # python compiles that one itself, and says what is wrong with it
        return 0
    return 1


def build(src, dest, jobs=None):
    """Makes dest and fills it; returns the number of files. Raises OSError when dest exists or cannot be written."""
    src, dest = os.path.abspath(src), os.path.abspath(dest)
    os.mkdir(dest, 0o755)
    work = []
    for f in lib_modules(src):
        work.append((f, os.path.join(dest, os.path.relpath(os.path.dirname(f), src))))
    for f in host_modules(src):
        entry = max((p for p in sys.path if p and f.startswith(p.rstrip("/") + "/")), key=len, default=None)
        if entry and entry != "/":
            work.append((f, dest + "/std" + os.path.dirname(f)))
    for d in {d for _, d in work}:
        os.makedirs(d, exist_ok=True)
    with concurrent.futures.ProcessPoolExecutor(jobs) as pool:
        made = sum(pool.map(compile_one, work, chunksize=8))
    make_python(dest)
    for base, _, files in os.walk(dest, topdown=False):
        for n in files:
            if not os.path.islink(os.path.join(base, n)):
                os.chmod(os.path.join(base, n), 0o444)
        os.chmod(base, 0o555)
    return made


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit("usage: bytecode.py SRC DIR [JOBS]")
    if not build(sys.argv[1], sys.argv[2], int(sys.argv[3]) if sys.argv[3:] else None):
        raise SystemExit("bytecode.py: nothing was compiled")
