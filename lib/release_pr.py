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

PR_ROWS = 100    # pr_find asks for one more, so a longer list shows as such
RUN_PAGE = 100   # the longest page of runs GitHub gives
RUN_PAGES = 10
JOB_PAGE = 100   # the jobs of a run are read in one page of this length, so a run of more jobs cannot be proven   # GitHub serves at most 1000 runs of a filtered list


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


def pages(text):
    """The responses of one paged read, each as strict as evidence()."""
    decoder = json.JSONDecoder(object_pairs_hook=unique_fields, parse_constant=invalid_constant)
    docs, text = [], text.strip()
    while text:
        doc, end = decoder.raw_decode(text)
        docs.append(doc)
        text = text[end:].lstrip()
    return docs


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


def from_fork(row, owner, name):
    """The list matches a branch name alone, so any fork can add a row to it.

    Leave a row out only when it is marked as another repository's and its head
    repository is another one (or null, a deleted fork). A row that contradicts
    itself stays and refuses.
    """
    def lower(key, part):
        value = row.get(key)
        value = value.get(part) if isinstance(value, dict) else None
        return value.lower() if isinstance(value, str) else None

    return (isinstance(row, dict) and row.get("isCrossRepository") is True
            and (lower("headRepositoryOwner", "login"), lower("headRepository", "name")) != (owner, name))


def identify(rows, repo, base, branch, head, previous=""):
    """List by head only. Never choose among different targets of this repository.

    With PREVIOUS, the head before a push, a pull request that still shows it and
    is right in everything else is `behind NUMBER`. That is not a match.
    """
    if not isinstance(rows, list):
        raise ValueError("invalid pull request list")
    if len(rows) > PR_ROWS:
        raise ValueError(f"more than {PR_ROWS} open pull requests from branches of this name, so the list may be incomplete")
    _, owner, name = repo.split("/")
    rows = [row for row in rows if not from_fork(row, owner, name)]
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
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", head):
        raise ValueError("wrong pull request head commit")
    if pr.get("headRefOid") != head:
        if previous and pr.get("headRefOid") == previous:
            return f"behind {number}"
        raise ValueError("wrong pull request head commit")
    return str(number)


def read_checks(text, rc):
    """The verdict of what `gh pr checks` printed.

    `unreadable` (or exit 1) is only for output that tells nothing. Output that
    shows a failed or pending check is never that, even when it is cut off or
    mixed with other text, and neither are rows with a result we do not know.
    Exit status 8 of gh says that checks are pending, whatever the text is.
    """
    try:
        rows = evidence(text)
    except (ValueError, RecursionError):
        if re.search(r'"bucket"\s*:\s*"(?:fail|cancel|pending)"', text):
            return rejected("the check list shows a failed or pending check, but it is cut off or mixed with other text")
        if rc == "8":
            return rejected(PENDING + "its output is no check list")
        raise
    try:
        return checks(rows, rc)
    except ValueError as exc:
        return rejected(exc)


PENDING = "gh says that checks are pending (exit 8), but "


def rejected(why, passed=0, failed=0, pending=0):
    """The first line of a rejection. The reason follows the counts."""
    return f"rejected {passed} {failed} {pending} {why}"


def checks(rows, rc):
    """Require explicit check results. A successful command alone proves nothing.

    Two verdicts tell apart what is not passed: `rejected` was read and is no
    evidence of a pass, `unreadable` gave nothing to read.
    """
    # gh can exit 1 for failed checks and 8 for pending checks.
    if not isinstance(rows, list) or not rows:
        return {"0": "nochecks", "8": rejected(PENDING + "lists none")}.get(rc, "unreadable")
    counts = {"pass": 0, "fail": 0, "pending": 0, "skipped": 0}
    lines = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise ValueError("the check list has a row that is no check with a name")
        name = " ".join(row["name"].split())
        if not name or not name.isprintable():
            raise ValueError("the check list has a check without a readable name")
        bucket = row.get("bucket")
        state = {"cancel": "fail", "skipping": "skipped"}.get(bucket, bucket) if isinstance(bucket, str) else None
        if state not in counts:
            raise ValueError(f'the check "{name}" has a result that qargi does not know')
        counts[state] += 1
        lines.append(f"{name}: {state}")
    # Other failures of gh can leave complete rows on stdout. They cannot prove
    # a pass, but a failed or pending row among them was read.
    tally = counts["pass"], counts["fail"], counts["pending"]
    if rc not in ("0", "1", "8"):
        return rejected("the check list shows a failed or pending check", *tally) if counts["fail"] or counts["pending"] else "unreadable"
    misfit = f"the exit status {rc} of gh does not fit the checks it lists"
    if (rc == "8" and counts["fail"]) or (rc == "1" and counts["pending"] and not counts["fail"]):
        return rejected(misfit, *tally)
    if counts["fail"]:
        verdict = "failing"
    elif counts["pending"] or rc == "8":
        verdict = "pending"
    elif rc != "0" or not counts["pass"]:
        return "\n".join([rejected(misfit if rc != "0" else "no check of the pull request passed", *tally), *lines])
    else:
        verdict = "candidate"  # The check list cannot establish run provenance.
    return "\n".join(["%s %d %d %d" % (verdict, *tally), *lines])


def outside(rows):
    """Rows that checks() found to be a candidate, on a head without a workflow.

    Nothing declares which checks are required there, so a skipped or neutral
    one is no pass.
    """
    for row in rows:
        if row["bucket"] != "pass":
            raise ValueError(f'the check "{" ".join(row["name"].split())}" did not pass, and without a workflow every reported check must')


# The results of GitHub (CheckRunState and StatusState) that are no pass, as gh sorts them.
FAILED = {"ACTION_REQUIRED", "CANCELLED", "ERROR", "FAILURE", "STARTUP_FAILURE", "TIMED_OUT"}
PENDING_STATES = {"EXPECTED", "IN_PROGRESS", "PENDING", "QUEUED", "STALE", "WAITING"}


def combined(text, rc, head, listed):
    """The verdict of GitHub's combined state of one commit, for a head without a workflow.

    `gh pr checks` keeps one row for each name, the check that started last, so
    a failed or running check of another app can be missing in its list. The
    combined state counts those of every app. LISTED is the number of rows gh gave.
    """
    if rc != "0":
        if re.search(r'"statusCheckRollup"\s*:\s*\{\s*"state"\s*:\s*"(?!SUCCESS")', text):
            return rejected("the combined state of the commit is no pass, and its answer is incomplete")
        return f"unreadable 0 0 0 the lookup of the combined state of the commit failed (exit {rc})"
    commit = evidence(text)["data"]["repository"]["object"]
    rollup = commit["statusCheckRollup"]
    contexts = rollup["contexts"]
    counts = {}
    for row in contexts["checkRunCountsByState"] + contexts["statusContextCountsByState"]:
        state, count = row["state"], row["count"]
        if type(count) is not int or count < 0:
            raise ValueError("invalid count")
        if count:
            counts[state] = counts.get(state, 0) + count
    for state in (rollup["state"], *counts):
        if not re.fullmatch(r"[A-Z_]+", state):
            raise ValueError("invalid state")
    total = sum(counts.values())
    if commit["oid"] != head or type(contexts["totalCount"]) is not int or total != contexts["totalCount"] or total < int(listed):
        raise ValueError("the combined state of the commit does not cover every listed check")
    passed = counts.get("SUCCESS", 0)
    failed = sum(n for state, n in counts.items() if state in FAILED)
    pending = sum(n for state, n in counts.items() if state in PENDING_STATES)
    if rollup["state"] == "SUCCESS" and passed == total:
        return f"outside {passed} 0 0"
    why = (f"GitHub's combined state of the commit is {rollup['state']}, with the results "
           + ", ".join(f"{n} {state}" for state, n in sorted(counts.items()))
           + ". The list of gh pr checks has only the last of the checks with one name")
    if failed or pending:
        return f"{'failing' if failed else 'pending'} {passed} {failed} {pending} {why}"
    return rejected(why, passed)


def page(doc, key):
    rows = doc[key]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= JOB_PAGE or type(doc["total_count"]) is not int
            or len(rows) != doc["total_count"] or not all(isinstance(row, dict) for row in rows)):
        raise ValueError("incomplete response")
    return rows


def positive(value):
    if type(value) is not int or value <= 0:
        raise ValueError("invalid id")
    return value


def run_rows(docs):
    """Every run of the head from its pages. A run that starts between two reads
    shifts the rows, which shows as another total or as a run listed twice.
    """
    total = docs[0]["total_count"] if docs else -1
    if type(total) is not int or not 0 <= total <= RUN_PAGE * RUN_PAGES:
        raise ValueError("incomplete response")
    rows = []
    for doc in docs:
        part = doc["workflow_runs"]
        if (doc["total_count"] != total or not isinstance(part, list) or not all(isinstance(row, dict) for row in part)
                or len(part) != min(RUN_PAGE, total - len(rows))):
            raise ValueError("incomplete response")
        rows += part
    if len(rows) != total or len({positive(row["id"]) for row in rows}) != total:
        raise ValueError("incomplete response")
    return rows


def fork_run(run):
    """A run for a fork's pull request at the same commit. It is no evidence for
    the release, nor does it supersede the release's run. The head repository is
    null once the fork is deleted. A run whose id and name disagree stays.
    """
    here, source = run["repository"], run["head_repository"]
    return source is None or (positive(source["id"]) != positive(here["id"])
                              and source["full_name"].lower() != here["full_name"].lower())


def github_run(docs, repo, base, branch, head, number):
    """The association can reflect a later edit. Also require the event-time title.

    Never search past a newer run of the workflow for this head, including a
    rerun in progress. Runs of forks do not count either way.
    """
    runs = [r for r in run_rows(docs) if not fork_run(r)]
    title = TITLE.format(number, base, head)
    candidates = [r for r in runs if r.get("display_title") == title]
    if not candidates:
        raise ValueError(f'no workflow run of this commit has the name "{title}"')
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
    if (run["event"] != "pull_request" or not isinstance(run.get("pull_requests"), list)
            or len(run["pull_requests"]) != 1):
        raise ValueError("the run does not name exactly one pull request")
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
    if [line for line in lines if re.match(r"""^['"]?run-name['"]?\s*:""", line)] != ["run-name: " + RUN_NAME]:
        raise ValueError("the workflow does not have the documented run-name line exactly once")
    declarations = [line.partition(":")[2] for line in lines if line.startswith("# qargi-release-checks:")]
    if len(declarations) != 1:
        raise ValueError('the workflow does not have exactly one "# qargi-release-checks:" line')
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
    try:
        required = evidence(declarations[0])
    except json.JSONDecodeError:
        raise ValueError('the "# qargi-release-checks:" line of the workflow is not a JSON list') from None
    require_success(required, jobs, rows)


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
            print(read_checks(sys.stdin.read(), *args))
        elif op == "outside":
            outside(evidence(sys.stdin.read()))
        elif op == "combined":
            print(combined(sys.stdin.read(), *args))
        elif op == "run-name":
            print("run-name: " + RUN_NAME)
        elif op == "github-run":
            print(github_run(pages(sys.stdin.read()), *args))
        elif op == "github-jobs":
            with open(3) as source, open(4) as rows:
                github_jobs(evidence(sys.stdin.read()), evidence(source.read()), evidence(rows.read()), *args)
        else:
            sys.exit(2)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        print(str(exc) if type(exc) is ValueError else "invalid response")
        sys.exit(1)
