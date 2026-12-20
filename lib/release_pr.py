"""Decode GitHub CLI responses for the release flow. All calls go through ghq."""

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
        verdict = "pass"
    return "\n".join([f"{verdict} {counts['pass']} {counts['fail']} {counts['pending']}", *lines])


if __name__ == "__main__":
    op, *args = sys.argv[1:]
    try:
        if op == "repository":
            print(repository(*args))
        elif op == "identify":
            print(identify(json.load(sys.stdin), *args))
        elif op == "checks":
            print(checks(json.load(sys.stdin), *args))
        else:
            sys.exit(2)
    except (ValueError, TypeError) as exc:
        print(str(exc) if type(exc) is ValueError else "invalid response")
        sys.exit(1)
