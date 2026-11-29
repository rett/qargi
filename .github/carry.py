#!/usr/bin/env python3
"""Carry the verdict of a passed whole-suite run to a push whose tree equals the tree that run tested.

Run by the `carry` job of .github/workflows/test.yml (push to develop only) as `python3 -I .github/carry.py`, in the checkout of the
pushed commit (full history). Standard library only. It ALWAYS exits 0: on any doubt (an API error, a rate limit, a missing object,
no matching run, anything unexpected) it answers carried=false and the workflow runs the whole suite. It never fails open to skipping.

What it does: T is the tree of the pushed commit. The candidates are the commits among its first ten ancestors through its parents
(`git log --max-count=10 SHA^@`) whose tree is T (for the push of `release finish` that is the tagged master merge and the release
head the pull request ran on). For each candidate it asks for the runs of the workflow test.yml at that commit and takes the first
that passes every rule:
  - the run is a `push` run, or a `pull_request` run of this repository whose every pull request has this repository's master as its
    base and a base commit that is an ancestor of the candidate (so the merge ref the run tested had the candidate's tree). A
    `workflow_dispatch` run is never a source;
  - its workflow is .github/workflows/test.yml, it is completed with the conclusion success, its head commit is the candidate and
    its head repository is this repository (no fork run);
  - it is no older than CARRY_MAX_AGE_DAYS (default 7);
  - its jobs (latest attempt) include `shard 1 of 5` to `shard 5 of 5` and `result`, all with the conclusion success (a fast-tier
    pull request run, or a run that was itself carried, has no such shards and is refused).
It trusts GitHub's record of the run and git's tree hash, and nothing a run wrote about itself.

Environment: GITHUB_REPOSITORY (owner/name), GITHUB_SHA (default HEAD), GITHUB_TOKEN, GITHUB_OUTPUT, GITHUB_STEP_SUMMARY,
GITHUB_SERVER_URL, GITHUB_API_URL, CARRY_MAX_AGE_DAYS. CARRY_API replaces the API base. CARRY_FIXTURES, a directory, replaces HTTP
altogether (used by tests/test_ci_carry.py): the answer to the list of runs of a commit is KEY.json with KEY the request path with
every `/` as `__` and `@COMMIT` at the end (`repos__o__r__actions__workflows__test.yml__runs@SHA.json`), the answer to the jobs of
a run is the same key of its path (`repos__o__r__actions__runs__12__jobs.json`); a file KEY.status holding a number is an HTTP error
with that status, and a missing file is a 404.

Writes to GITHUB_OUTPUT: carried=true|false, carried_from=<URL of the source run, empty when false>, tree=<T>; prints one reason line
and adds it to the step summary."""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

WORKFLOW = "test.yml"
WORKFLOW_PATH = ".github/workflows/test.yml"
SHARDS = 5
CANDIDATES = 10        # how many commits behind the pushed one are looked at
PER_PAGE = 50          # runs asked for at one commit
BASE_BRANCH = "master"
TIMEOUT = 20           # seconds for one request
MAX_BODY = 4_000_000
SHA = re.compile(r"[0-9a-f]{40}")


class Refuse(Exception):
    """Not carried, with the reason (one line)."""


def git(*args):
    p = subprocess.run(["git", *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def fixture_key(path, query):
    key = path.strip("/").replace("/", "__")
    if query.get("head_sha"):
        key += "@" + query["head_sha"]
    return key


def api(path, query):
    """The decoded JSON answer of GET path?query; Refuse on any error."""
    fixtures = os.environ.get("CARRY_FIXTURES")
    if fixtures:
        key = os.path.join(fixtures, fixture_key(path, query))
        if os.path.exists(key + ".status"):
            with open(key + ".status") as f:
                raise Refuse("the API answered %s for %s" % (f.read().strip(), path))
        try:
            with open(key + ".json") as f:
                body = f.read()
        except OSError:
            raise Refuse("the API has no answer for %s (404)" % path)
    else:
        token = os.environ.get("GITHUB_TOKEN", "")
        if not token:
            raise Refuse("no GITHUB_TOKEN")
        base = (os.environ.get("CARRY_API") or os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
        url = base + path + "?" + "&".join("%s=%s" % kv for kv in query.items())
        req = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "qargi-carry"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                body = r.read(MAX_BODY).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise Refuse("the API answered %s for %s" % (e.code, path))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Refuse("the API could not be reached for %s (%s)" % (path, type(e).__name__))
    try:
        doc = json.loads(body)
    except ValueError:
        raise Refuse("the answer for %s is not JSON" % path)
    if not isinstance(doc, dict):
        raise Refuse("the answer for %s is not an object" % path)
    return doc


def max_age():
    raw = os.environ.get("CARRY_MAX_AGE_DAYS", "7")
    try:
        days = float(raw)
    except ValueError:
        raise Refuse("CARRY_MAX_AGE_DAYS is not a number: %r" % raw[:20])
    if days <= 0:
        raise Refuse("CARRY_MAX_AGE_DAYS is not positive")
    return timedelta(days=days)


def same_repo(name, repo):
    return isinstance(name, str) and name.lower() == repo.lower()


def pull_requests_ok(run, commit, repo):
    """None when every pull request of a pull_request run has master of this repository as its base, a base commit that is an
    ancestor of the commit (git: then the merge ref the run tested has the tree of the commit), and the commit as its head; else
    the reason."""
    prs = run.get("pull_requests")
    if not isinstance(prs, list) or not prs:
        return "a pull request run that names no pull request"
    for pr in prs:
        if not isinstance(pr, dict):
            return "a pull request entry that is not an object"
        base, head = pr.get("base"), pr.get("head")
        if not isinstance(base, dict) or not isinstance(head, dict):
            return "a pull request entry with no base or head"
        if base.get("ref") != BASE_BRANCH:
            return "a pull request into %s, not %s" % (str(base.get("ref"))[:40], BASE_BRANCH)
        for side in (base, head):
            url = (side.get("repo") or {}).get("url")
            if url is not None and not (isinstance(url, str) and url.lower().endswith("/repos/" + repo.lower())):
                return "a pull request of another repository"
        if head.get("sha") not in (None, commit):
            return "a pull request whose head is not the commit of the run"
        sha = base.get("sha")
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            return "a pull request with no base commit"
        rc, _ = git("merge-base", "--is-ancestor", sha, commit)
        if rc != 0:
            return "the base commit %s of the pull request is not an ancestor of the commit" % sha[:12]
    return None


def refuse_run(run, commit, repo, now, age):
    """None when the run qualifies as a source (before its jobs are read), else the reason."""
    if not isinstance(run.get("id"), int) or isinstance(run.get("id"), bool):
        return "a run with no numeric id"
    path = run.get("path")
    if not isinstance(path, str) or not (path == WORKFLOW_PATH or path.startswith(WORKFLOW_PATH + "@")):
        return "a run of another workflow (%s)" % str(path)[:60]
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        return "a run that did not succeed (%s/%s)" % (str(run.get("status"))[:20], str(run.get("conclusion"))[:20])
    if run.get("head_sha") != commit:
        return "a run of another commit"
    if not same_repo((run.get("head_repository") or {}).get("full_name"), repo):
        return "a run from another repository (a fork)"
    event = run.get("event")
    if event == "pull_request":
        why = pull_requests_ok(run, commit, repo)
        if why:
            return why
    elif event != "push":
        return "a %s run (only push and pull request runs are sources)" % str(event)[:30]
    stamp = run.get("run_started_at") or run.get("created_at")
    try:
        when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        if when.tzinfo is None:
            raise ValueError
    except ValueError:
        return "a run with no usable date"
    if now - when > age:
        return "a run from %s, older than %g days" % (when.strftime("%Y-%m-%d"), age.total_seconds() / 86400)
    return None


def jobs_ok(run_id, repo):
    """None when the latest attempt has all five shards and the result job with the conclusion success, else the reason."""
    doc = api("/repos/%s/actions/runs/%d/jobs" % (repo, run_id), {"filter": "latest", "per_page": "100"})
    jobs = doc.get("jobs")
    if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
        return "no job list"
    if isinstance(doc.get("total_count"), int) and doc["total_count"] > len(jobs):
        return "more jobs than one page"
    for name in ["shard %d of %d" % (i, SHARDS) for i in range(1, SHARDS + 1)] + ["result"]:
        found = [j for j in jobs if j.get("name") == name]
        if not found:
            return "no job '%s' (a run of the fast tier, or one that was itself carried)" % name
        if any(j.get("conclusion") != "success" for j in found):
            return "job '%s' did not succeed" % name
    return None


def decide(repo, sha):
    """(source run URL, tree) or Refuse."""
    age = max_age()
    now = datetime.now(timezone.utc)
    rc, tree = git("rev-parse", "--verify", sha + "^{tree}")
    if rc != 0 or not SHA.fullmatch(tree):
        raise Refuse("the tree of %s cannot be read" % sha[:12])
    rc, out = git("log", "--max-count=%d" % CANDIDATES, "--format=%H %T", sha + "^@")
    if rc != 0:
        raise Refuse("the parents of %s cannot be listed" % sha[:12])
    candidates = [l.split()[0] for l in out.splitlines() if len(l.split()) == 2 and l.split()[1] == tree]
    if not candidates:
        raise Refuse("no commit among the %d behind %s has its tree: nothing to carry" % (CANDIDATES, sha[:12]))
    server = (os.environ.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    why = []
    for commit in candidates:
        doc = api("/repos/%s/actions/workflows/%s/runs" % (repo, WORKFLOW),
                  {"head_sha": commit, "status": "success", "per_page": str(PER_PAGE)})
        runs = doc.get("workflow_runs")
        if not isinstance(runs, list):
            raise Refuse("the list of runs of %s is malformed" % commit[:12])
        for run in runs:
            if not isinstance(run, dict):
                continue
            reason = refuse_run(run, commit, repo, now, age) or jobs_ok(run["id"], repo)
            if reason is None:
                return "%s/%s/actions/runs/%d" % (server, repo, run["id"]), tree
            why.append("%s: run %s: %s" % (commit[:12], run.get("id"), reason))
        if not runs:
            why.append("%s: no successful run" % commit[:12])
    raise Refuse("no run with tree %s qualifies (%s)" % (tree[:12], "; ".join(why[:4])))


def emit(carried, source, tree, reason):
    reason = " ".join(str(reason).split())[:600]
    line = "carry: %s" % reason
    print(line)
    for var, text in (("GITHUB_OUTPUT", "carried=%s\ncarried_from=%s\ntree=%s\n" % ("true" if carried else "false", source, tree)),
                      ("GITHUB_STEP_SUMMARY", "%s\n" % line)):
        path = os.environ.get(var)
        if path:
            try:
                with open(path, "a") as f:
                    f.write(text)
            except OSError as e:
                print("carry: cannot write %s (%s)" % (var, type(e).__name__))


def main():
    carried, source, tree, reason = False, "", "", "not carried"
    try:
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise Refuse("GITHUB_REPOSITORY is not owner/name")
        source, tree = decide(repo, os.environ.get("GITHUB_SHA") or "HEAD")
        carried = True
        reason = "carried the verdict of the whole suite of %s (tree %s)" % (source, tree)
    except Refuse as e:
        source, tree, reason = "", "", "not carried: %s" % e
    except BaseException as e:   # never fail the job: no verdict carried means the whole suite runs
        source, tree, reason = "", "", "not carried: unexpected %s" % type(e).__name__
    emit(carried, source, tree, reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
