"""Decode GitHub CLI responses for the release flow. All calls go through ghq."""

import base64
import hashlib
import json
import re
import sys


def repository(url):
    """Pin the host too. Never turn a local path or another forge into github.com."""
    match = re.fullmatch(
        r"(?:(?:https://|ssh://git@)github\.com/|git@github\.com:)"
        r"([a-z0-9_-]+)/([a-z0-9_.-]+)/?", url, re.ASCII | re.IGNORECASE)
    if not match:
        # Scope even an offline override to the configured URL without exposing it.
        return "unsupported-" + hashlib.sha256(url.encode()).hexdigest()
    owner, name = match.groups()
    name = name.lower().removesuffix(".git")
    if name in ("", ".", ".."):
        raise ValueError("invalid repository name")
    return f"github.com/{owner.lower()}/{name}"


def identify(rows, repo, base, branch, head):
    """List by head only, with room for two. Never choose among different targets."""
    if not isinstance(rows, list):
        raise ValueError("invalid pull request list")
    if not rows:
        return "nopr"
    if len(rows) != 1:
        raise ValueError("ambiguous pull requests")
    pr, = rows
    if not isinstance(pr, dict):
        raise ValueError("invalid pull request")
    number = pr.get("number")
    if type(number) is not int or number <= 0 or pr.get("state") != "OPEN":
        raise ValueError("expected a numbered open pull request")
    url = pr.get("url")
    if not isinstance(url, str) or not url.isascii() or url.lower() != f"https://{repo}/pull/{number}":
        raise ValueError("wrong pull request repository or number")
    _, owner, name = repo.split("/")
    source = pr.get("headRepository")
    account = pr.get("headRepositoryOwner")
    if (pr.get("isCrossRepository") is not False or
            not isinstance(source, dict) or not isinstance(source.get("name"), str) or
            not source["name"].isascii() or source["name"].lower() != name or
            str(source.get("nameWithOwner", f"{owner}/{name}")).lower() != f"{owner}/{name}" or
            not isinstance(account, dict) or not isinstance(account.get("login"), str) or
            not account["login"].isascii() or account["login"].lower() != owner):
        raise ValueError("wrong pull request head repository")
    if pr.get("baseRefName") != base:
        raise ValueError(f"wrong pull request base (expected {base})")
    if pr.get("headRefName") != branch:
        raise ValueError("wrong pull request head branch")
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", head) or pr.get("headRefOid") != head:
        raise ValueError("wrong pull request head commit")
    return str(number)


def checks(rows, rc):
    """Require explicit check results. A successful command alone proves nothing."""
    if not isinstance(rows, list) or not rows:
        return "nochecks"
    counts = {"pass": 0, "fail": 0, "pending": 0, "skipped": 0}
    lines = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise ValueError("invalid check")
        name = " ".join(row["name"].split())
        bucket = row.get("bucket")
        state = {"cancel": "fail", "skipping": "skipped"}.get(bucket, bucket)
        if not name or not name.isprintable() or state not in counts:
            raise ValueError("unknown check result")
        counts[state] += 1
        lines.append(f"{name}: {state}")
    if counts["fail"]:
        verdict = "failing"
    elif counts["pending"] or rc == "8":
        verdict = "pending"
    elif rc != "0" or not counts["pass"]:
        verdict = "unchecked"
    else:
        verdict = "candidate"  # The check list cannot establish run provenance.
    return "\n".join([f"{verdict} {counts['pass']} {counts['fail']} {counts['pending']}", *lines])


def page(doc, key):
    rows = doc[key]
    if (not isinstance(rows, list) or not rows or type(doc["total_count"]) is not int
            or len(rows) != doc["total_count"] or not all(isinstance(row, dict) for row in rows)):
        raise ValueError("incomplete response")
    return rows


def positive(value):
    if type(value) is not int or value <= 0:
        raise ValueError("invalid id")
    return value


def github_run(doc, repo, base, branch, head, number):
    """The association can reflect a later edit. Also require the event-time title.

    Never search past a newer run of the workflow for this head, including a
    rerun in progress. The API response must fit in one bounded page.
    """
    runs = page(doc, "workflow_runs")
    title = f"qargi release PR {number} into {base} at {head}"
    candidates = [r for r in runs if r.get("display_title") == title]
    run = max(candidates, key=lambda r: positive(r["run_number"]))
    workflow = positive(run["workflow_id"])
    path = run["path"]
    if (not re.fullmatch(r"\.github/workflows/[a-zA-Z0-9_.-]+\.ya?ml", path)
            or any(r["workflow_id"] != workflow or r["path"] != path for r in candidates)
            or any(r is not run and (r["workflow_id"] == workflow or r["path"] == path)
                   and positive(r["run_number"]) >= run["run_number"] for r in runs)):
        raise ValueError("ambiguous or superseded run")
    slug = repo.removeprefix("github.com/")
    if (run["event"] != "pull_request" or run["head_sha"] != head or run["head_branch"] != branch
            or run["status"] != "completed" or run["conclusion"] != "success"):
        raise ValueError("no successful pull request run at this head")
    pr, = run["pull_requests"]
    if (positive(pr["number"]) != int(number) or pr["head"]["ref"] != branch
            or pr["head"]["sha"] != head or pr["base"]["ref"] != base):
        raise ValueError("wrong run association")
    for source in (run["repository"], run["head_repository"]):
        if not source["full_name"].isascii() or source["full_name"].lower() != slug:
            raise ValueError("wrong run repository")
    repo_id = positive(run["repository"]["id"])
    for source in (run["head_repository"], pr["head"]["repo"], pr["base"]["repo"]):
        if positive(source["id"]) != repo_id:
            raise ValueError("wrong repository id")
    return f"{positive(run['id'])} {positive(run['run_attempt'])} {path}"


def require_success(required, jobs, checks):
    """Each required job must pass in the proven run and in the current check list.

    Both observations supply (name, job identity, succeeded). Reject ambiguity
    even when two results with the same name agree.
    """
    if (not isinstance(required, list) or not required or len(set(required)) != len(required)
            or not all(isinstance(name, str) and name.strip() for name in required)):
        raise ValueError("invalid required jobs")
    for name in required:
        (_, job, passed), = [row for row in jobs if row[0] == name]
        (_, check, green), = [row for row in checks if row[0] == name]
        if not passed or not green or not job or job != check:
            raise ValueError("required check does not match a successful job")


def github_jobs(doc, source, checks_doc, path, repo, head, run, attempt):
    """Only the reviewed workflow at the release commit can declare its required jobs."""
    if source["path"] != path or source["type"] != "file" or source["encoding"] != "base64":
        raise ValueError("missing workflow")
    contents = base64.b64decode(source["content"].replace("\n", ""), validate=True).decode()
    declaration, = re.findall(r"^# qargi-release-checks: (.+)$", contents, re.M)
    jobs = []
    for job in page(doc, "jobs"):
        if (positive(job["run_id"]) != int(run) or positive(job["run_attempt"]) != int(attempt)
                or job["head_sha"] != head):
            raise ValueError("wrong job origin")
        link = f"https://{repo}/actions/runs/{run}/job/{positive(job['id'])}"
        jobs.append((job["name"], link, job["status"] == "completed" and job["conclusion"] == "success"))
    rows = [(c["name"], (c.get("link") or "").lower(), c["bucket"] == "pass") for c in checks_doc]
    require_success(json.loads(declaration), jobs, rows)


if __name__ == "__main__":
    op, *args = sys.argv[1:]
    try:
        if op == "repository":
            print(repository(*args))
        elif op == "identify":
            print(identify(json.load(sys.stdin), *args))
        elif op == "checks":
            print(checks(json.load(sys.stdin), *args))
        elif op == "github-run":
            print(github_run(json.load(sys.stdin), *args))
        elif op == "github-jobs":
            with open(3) as source, open(4) as rows:
                github_jobs(json.load(sys.stdin), json.load(source), json.load(rows), *args)
        else:
            sys.exit(2)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        print(str(exc) if type(exc) is ValueError else "invalid response")
        sys.exit(1)
