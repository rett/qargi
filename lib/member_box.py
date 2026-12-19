"""qargi __box RUN: launch one member script from the lead's side."""
import contextlib
import io
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

import attempts
import local_run
import member_sandbox
import paths
import provider

SCRIPT_LIMIT = 1 << 20


def open_run(run):
    """Only the lead's registry supplies policy. Never consult RUN/tmpdir or the other run files."""
    registry = os.path.join(paths.state(), "local-runs.jsonl")
    if os.path.islink(registry) or not os.path.isfile(registry):
        raise ValueError("cannot read the run registry")
    row = local_run.registry_line(run)
    # The reader resolves aliases. Require the exact name prepare recorded.
    if row.get("run") != run:
        raise ValueError("unknown run or unreadable registry")
    if row.get("closed") or row.get("cleaned"):
        raise ValueError("run is closed or cleaned")
    if "command_request" in row:
        raise ValueError("command runtime cannot use the per-call sandbox")
    runtime = row.get("in_session_runtime")
    if not isinstance(runtime, str) or not provider.NAME_RE.fullmatch(runtime) or row.get("runtime", runtime) != runtime:
        raise ValueError("no consistent in-session runtime in the registry; re-prepare the run")
    mark = os.environ.get("QARGI_MEMBER_RUN")
    if mark is not None and (not mark or os.path.realpath(mark) != run):
        raise ValueError("run differs from QARGI_MEMBER_RUN")
    tmp = row.get("tmpdir")
    if not isinstance(tmp, str) or os.path.realpath(tmp) != tmp or not os.path.isdir(tmp):
        raise ValueError("missing or redirected registry TMP")
    if "lifecycle" in row:
        # For prepared runs verify the directory's identity and generation
        # against private state as local run does, even if the name still fits.
        store = attempts.Store(run)
        if local_run.launch_tmp(store, run) != tmp:
            raise ValueError("TMP does not match the registry")
        if store.authority(active=True) != row:
            raise ValueError("run registry changed during launch")
    return row


def child_stderr(reader, output):
    """Hold a short bwrap diagnostic until we know whether the helper ran.

    A member can write arbitrarily much. Stream larger output straight
    through, without a writable host file or an unbounded buffer.
    """
    with reader:
        first = reader.read(4096)
        if len(first) < 4096:
            return first
        output.write(first)
        shutil.copyfileobj(reader, output)
        return b""


def launch(row, script):
    # run() reports setup failures itself, separately from fd 2 of bwrap
    # and bash. A script that exits 125 still owns all of its stderr.
    output = sys.stderr.buffer
    diagnostic = io.StringIO()
    with ThreadPoolExecutor(max_workers=1) as pool:
        r, w = os.pipe()
        with os.fdopen(w, "wb") as writer, contextlib.redirect_stderr(diagnostic):
            pending = pool.submit(child_stderr, os.fdopen(r, "rb"), output)
            status = member_sandbox.run(row, script, stderr=writer)
        detail = pending.result()
    if diagnostic.getvalue():
        reason = diagnostic.getvalue().removeprefix("qargi box: ").strip()
        if detail:
            reason += ": " + detail.decode("utf-8", "replace").splitlines()[0][:300]
        raise ValueError(reason)
    output.write(detail)
    return status


def main(argv):
    try:
        if len(argv) != 1:
            raise ValueError("expected one RUN")
        data = sys.stdin.buffer.read(SCRIPT_LIMIT + 1)
        if len(data) > SCRIPT_LIMIT:
            raise ValueError("script larger than 1 MiB")
        return launch(open_run(argv[0]), data.decode("utf-8"))
    except (attempts.Refuse, local_run.Stop, OSError, ValueError, RuntimeError) as e:
        print("qargi box:", " ".join(str(e).splitlines()), file=sys.stderr)
        return 125
