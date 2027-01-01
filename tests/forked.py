"""`run` stands in for subprocess.run([sys.executable, "-I", SCRIPT, ...]) where a test makes hundreds of them: after a real first run, each is a
fork that executes the script with the argv, environment, working directory and sys.path of a real run and imports the modules of qargi anew."""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# read when an interpreter starts, so a fork cannot take them over
START_KEYS = ("LANG", "LANGUAGE")
_path, _code, _started, _learned = None, {}, set(), set()


def _start(env):
    return {k: v for k, v in env.items() if k.startswith(("PYTHON", "LC_")) or k in START_KEYS}


def _isolated_path():
    global _path
    if _path is None:
        _path = json.loads(subprocess.run([sys.executable, "-I", "-c", "import json, sys; print(json.dumps(sys.path))"], capture_output=True, check=True).stdout)
    return _path


def _code_of(script):
    st = os.stat(script)
    key = (script, st.st_mtime_ns, st.st_size, st.st_ino)
    if key not in _code:
        with open(script, "rb") as f:
            _code[key] = compile(f.read(), script, "exec")
    return _code[key]


def _ours(module, path):
    at = getattr(module, "__file__", None)
    return bool(at) and not any(os.path.abspath(at).startswith(p + os.sep) for p in path)


def _child(script, code, args, env, cwd, files, path, learn):
    import atexit
    import threading
    import types
    import warnings
    atexit._clear()
    for n, f in enumerate(files):
        os.dup2(f.fileno(), n)
    os.closerange(3, learn)
    os.closerange(learn + 1, 1024)
    if cwd is not None:
        os.chdir(cwd)
    os.environ.clear()
    os.environ.update(env)
    time.tzset()
    warnings.resetwarnings()
    for kind in (ResourceWarning, ImportWarning, PendingDeprecationWarning, DeprecationWarning):
        warnings.simplefilter("ignore", kind)
    warnings.filterwarnings("default", category=DeprecationWarning, module="__main__")
    tempfile.tempdir = None
    for name, module in list(sys.modules.items()):
        if name == "__main__" or _ours(module, path):
            del sys.modules[name]
    sys.path[:] = path
    sys.argv[:] = [script, *args]
    for n, name, mode in ((0, "stdin", "r"), (1, "stdout", "w"), (2, "stderr", "w")):
        was = getattr(sys, "__%s__" % name)
        new = io.TextIOWrapper(open(n, mode + "b", closefd=False), encoding=was.encoding, errors=was.errors, line_buffering=n == 2)
        setattr(sys, name, new)
        setattr(sys, "__%s__" % name, new)
    main = types.ModuleType("__main__")
    main.__file__ = script
    main.__builtins__ = __builtins__
    sys.modules["__main__"] = main
    rc = 0
    try:
        exec(code, main.__dict__)
    except SystemExit as e:
        rc = e.code
        if rc is None:
            rc = 0
        elif not isinstance(rc, int):
            print(rc, file=sys.stderr)
            rc = 1
    except BaseException:
        traceback.print_exc()
        rc = 1
    threading._shutdown()
    atexit._run_exitfuncs()
    sys.stdout.flush()
    sys.stderr.flush()
    os.write(learn, " ".join(n for n in sys.modules if n.partition(".")[0] in sys.stdlib_module_names and not n.startswith("__")).encode())
    return rc & 0xff


def run(script, *args, env=None, cwd=None, input=None):
    """The CompletedProcess, with text in stdout and stderr; no input is an empty standard input."""
    args, env = [str(a) for a in args], dict(os.environ if env is None else env)
    if script not in _started or _start(env) != _start(os.environ):
        _started.add(script)
        return subprocess.run([sys.executable, "-I", script, *args], capture_output=True, text=True, input=input or "", env=env, cwd=cwd)
    path, code = _isolated_path(), _code_of(script)
    with tempfile.TemporaryFile() as i, tempfile.TemporaryFile() as o, tempfile.TemporaryFile() as e, tempfile.TemporaryFile() as learn:
        i.write((input or "").encode(errors="surrogateescape"))
        i.seek(0)
        sys.stdout.flush()
        sys.stderr.flush()
        pid = os.fork()
        if pid == 0:
            rc = 1
            try:
                rc = _child(script, code, args, env, cwd, (i, o, e), path, learn.fileno())
            except BaseException:
                os.write(2, traceback.format_exc().encode(errors="replace"))
            finally:
                os._exit(rc)
        rc = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        learn.seek(0)
        for name in learn.read().decode().split():
            if name not in _learned:
                _learned.add(name)
                # so that the next fork has it
                try:
                    __import__(name)
                except ImportError:
                    pass
        o.seek(0)
        e.seek(0)
        return subprocess.CompletedProcess([sys.executable, "-I", script, *args], rc, *(re.sub("\r\n?", "\n", f.read().decode()) for f in (o, e)))
