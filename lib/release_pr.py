"""GitHub evidence adapter for releases. All CLI calls go through ghq."""

import base64
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_evidence import Job, Scope, require_run, require_success


# A literal declaration in the reviewed workflow. Never evaluate project code.
TITLE = "qargi release PR {0} into {1} at {2}"
RUN_NAME = ("${{ github.event_name == 'pull_request' && format('" + TITLE + "', "
            "github.event.number, github.base_ref, github.event.pull_request.head.sha) || github.ref_name }}")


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


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate response field")
    return fields


def invalid_constant(value):
    raise ValueError("invalid JSON constant")


def evidence(text):
    """Reject conflicting fields and non-JSON constants even in nested objects."""
    return json.loads(text, object_pairs_hook=unique_fields, parse_constant=invalid_constant)


def github_ref(stream, repo, branch, head):
    """Check both resource URLs in case the API followed a repository redirect."""
    doc = evidence(stream.read())
    ref = f"refs/heads/{branch}"
    obj = doc["object"]
    if (doc["ref"] != ref or obj["type"] != "commit" or obj["sha"] != head
            or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", head)):
        raise ValueError("wrong branch or commit")
    prefix = "https://api.github.com/repos/" + repo.removeprefix("github.com/")
    for url, path in ((doc["url"], f"/git/{ref}"), (obj["url"], f"/git/commits/{head}")):
        if (not isinstance(url, str) or not url.isascii()
                or url[:len(prefix)].lower() != prefix or url[len(prefix):] != path):
            raise ValueError("wrong ref or commit URL")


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
    # gh can exit 1 for failed checks and 8 for pending checks. Other
    # failures can leave complete rows on stdout. Discard those rows.
    if rc not in ("0", "1", "8"):
        return "unverified"
    if not isinstance(rows, list) or not rows:
        return "nochecks" if rc == "0" else "unchecked"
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
    if (rc == "8" and counts["fail"]) or (rc == "1" and counts["pending"] and not counts["fail"]):
        return "unverified"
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
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 100 or type(doc["total_count"]) is not int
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
    title = TITLE.format(number, base, head)
    candidates = [r for r in runs if r.get("display_title") == title]
    run = max(candidates, key=lambda r: positive(r["run_number"]))
    workflow = positive(run["workflow_id"])
    path = run["path"]
    if (not re.fullmatch(r"\.github/workflows/[a-zA-Z0-9_.-]+\.ya?ml", path)
            or any(r["workflow_id"] != workflow or r["path"] != path for r in candidates)
            or any(r is not run and (r["workflow_id"] == workflow or r["path"] == path)
                   and positive(r["run_number"]) >= run["run_number"] for r in runs)):
        raise ValueError("ambiguous or superseded run")
    # The event title and the API association are independent requirements.
    # An empty association (for example after closure) proves nothing.
    if run["event"] != "pull_request" or not isinstance(run.get("pull_requests"), list):
        raise ValueError("missing pull request association")
    pr, = run["pull_requests"]
    for source in (run["repository"], run["head_repository"]):
        if not source["full_name"].isascii() or "github.com/" + source["full_name"].lower() != repo:
            raise ValueError("wrong run repository")
    repo_id = positive(run["repository"]["id"])
    for source in (run["head_repository"], pr["head"]["repo"], pr["base"]["repo"]):
        if positive(source["id"]) != repo_id:
            raise ValueError("wrong repository id")
    # Selection by the exact title above establishes the event number and base.
    require_run(Scope(repo, base, branch, head, int(number)),
                Scope(repo, base, run["head_branch"], run["head_sha"], int(number)),
                Scope(repo, pr["base"]["ref"], pr["head"]["ref"], pr["head"]["sha"], positive(pr["number"])),
                run["status"] == "completed" and run["conclusion"] == "success")
    return f"{positive(run['id'])} {positive(run['run_attempt'])} {path}"


def job_link(link, repo, run):
    """Only repository spelling can vary in a canonical Actions job URL."""
    prefix = f"https://{repo}"
    if (isinstance(link, str) and link.isascii() and link[:len(prefix)].lower() == prefix
            and re.fullmatch(rf"/actions/runs/{run}/job/[1-9][0-9]*", link[len(prefix):])):
        return prefix + link[len(prefix):]
    return ""


def github_jobs(doc, source, checks_doc, path, repo, head, run, attempt):
    """Only the reviewed workflow at the release commit can declare its required jobs."""
    if source["path"] != path or source["type"] != "file" or source["encoding"] != "base64":
        raise ValueError("missing workflow")
    contents = base64.b64decode(source["content"].replace("\n", ""), validate=True).decode()
    # Require the event expression even when a hard-coded title would match.
    # This deliberately supports one plain, top-level line, not arbitrary YAML.
    lines = contents.splitlines()
    run_name, = [line for line in lines if re.match(r"""^['"]?run-name['"]?\s*:""", line)]
    if run_name != "run-name: " + RUN_NAME:
        raise ValueError("workflow does not record the release event")
    declaration, = [line.partition(":")[2] for line in lines if line.startswith("# qargi-release-checks:")]
    jobs = []
    for job in page(doc, "jobs"):
        if (positive(job["run_id"]) != int(run) or positive(job["run_attempt"]) != int(attempt)
                or job["head_sha"] != head):
            raise ValueError("wrong job origin")
        link = job_link(job.get("html_url"), repo, run)
        if link != f"https://{repo}/actions/runs/{run}/job/{positive(job['id'])}":
            raise ValueError("missing or conflicting job link")
        jobs.append(Job(job["name"], link, job["status"] == "completed" and job["conclusion"] == "success"))
    rows = [Job(c["name"], job_link(c.get("link"), repo, run), c["bucket"] == "pass") for c in checks_doc]
    require_success(evidence(declaration), jobs, rows)


if __name__ == "__main__":
    op, *args = sys.argv[1:]
    try:
        if op == "repository":
            print(repository(*args))
        elif op == "github-ref":
            github_ref(sys.stdin, *args)
        elif op == "identify":
            print(identify(evidence(sys.stdin.read()), *args))
        elif op == "checks":
            print(checks(evidence(sys.stdin.read()), *args))
        elif op == "github-run":
            print(github_run(evidence(sys.stdin.read()), *args))
        elif op == "github-jobs":
            with open(3) as source, open(4) as rows:
                github_jobs(evidence(sys.stdin.read()), evidence(source.read()), evidence(rows.read()), *args)
        else:
            sys.exit(2)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        print(str(exc) if type(exc) is ValueError else "invalid response")
        sys.exit(1)
