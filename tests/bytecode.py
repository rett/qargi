"""`python3 -I -B tests/bytecode.py SRC DIR`: DIR gets the bytecode of SRC/lib and of the host modules that lib/, bin/ and tests/ import.
Checked-hash files (PEP 552), so an edited source is never run from an old one; DIR is read-only.
Layout: DIR/lib, DIR/std/PATH, DIR/roots."""
import concurrent.futures
import contextlib
import importlib
import importlib.util
import io
import os
import py_compile
import re
import sys
import warnings

SOURCES = ("lib", "bin", "tests")
IMPORT = re.compile(r"\b(?:import|from)\s+([A-Za-z_][\w.]*(?:\s+as\s+\w+)?(?:\s*,\s*[A-Za-z_][\w.]*(?:\s+as\s+\w+)?)*)")
# these act when imported (browser, text) or need a display
SKIP = {"antigravity", "this", "idlelib", "turtle", "turtledemo", "tkinter", "__main__"}
ALWAYS = ("runpy", "json.tool", "yaml")


def imported_names(src):
    """Standard-library names imported anywhere under SOURCES: a name too many costs a compilation, one too few an import's speed."""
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
    names = {n for n in names if n.split(".")[-1] != "__main__"}  # a program: it runs when imported
    return sorted(n for n in names if n in ALWAYS or (n.split(".")[0] in sys.stdlib_module_names and n.split(".")[0] not in SKIP))


def host_modules(src):
    with contextlib.redirect_stdout(io.StringIO()):
        for name in imported_names(src):
            try:
                importlib.import_module(name)
            except (Exception, SystemExit):  # no module here, or a program that exits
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
            warnings.simplefilter("error", SyntaxWarning)  # python warns only when it compiles: leave such a source uncached, so every start says it
            py_compile.compile(source, cfile=cached, dfile=source, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
    except (py_compile.PyCompileError, OSError, ValueError):
        return 0
    return 1


def build(src, dest, jobs=None):
    """Make dest and fill it; returns the number of files. OSError when dest exists or cannot be written."""
    src = os.path.abspath(src)
    os.mkdir(dest, 0o755)
    work, roots = [], set()
    for f in lib_modules(src):
        work.append((f, os.path.join(dest, os.path.relpath(os.path.dirname(f), src))))
    for f in host_modules(src):
        entry = max((p for p in sys.path if p and f.startswith(p.rstrip("/") + "/")), key=len, default=None)
        if entry and entry != "/":
            roots.add(entry.rstrip("/"))
            work.append((f, dest + "/std" + os.path.dirname(f)))
    roots = sorted(r for r in roots if not any(r.startswith(o + "/") for o in roots))
    for d in {d for _, d in work}:
        os.makedirs(d, exist_ok=True)
    with concurrent.futures.ProcessPoolExecutor(jobs) as pool:
        made = sum(pool.map(compile_one, work, chunksize=8))
    with open(os.path.join(dest, "roots"), "w") as f:
        f.write("".join(r + "\n" for r in roots))
    for base, _, files in os.walk(dest, topdown=False):
        for n in files:
            os.chmod(os.path.join(base, n), 0o444)
        os.chmod(base, 0o555)
    return made


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit("usage: bytecode.py SRC DIR [JOBS]")
    if not build(sys.argv[1], sys.argv[2], int(sys.argv[3]) if sys.argv[3:] else None):
        raise SystemExit("bytecode.py: nothing was compiled")
