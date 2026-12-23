"""Release CI policy. Adapters supply observed identities and outcomes as data."""

import json
from typing import NamedTuple


class Scope(NamedTuple):
    repository: str
    base: str
    branch: str
    head: str
    number: int


class Job(NamedTuple):
    name: str
    identity: str
    passed: bool


def require_run(expected: Scope, event: Scope, association: Scope, passed: bool):
    """A current association alone cannot say which target started the run."""
    if (not all(isinstance(field, str) and field.strip() for field in expected[:-1])
            or type(expected.number) is not int or expected.number <= 0
            or event != expected or association != expected or passed is not True):
        raise ValueError("no successful run for this release")


def require_success(required: list[str], jobs: list[Job], checks: list[Job]):
    """Match each declared job once in the proven attempt and once in live checks."""
    if (not isinstance(required, list) or not required
            or not all(isinstance(name, str) and name.strip() for name in required)
            or len(set(required)) != len(required)):
        raise ValueError("invalid required jobs")
    seen = set()
    for name in required:
        for rows, place in ((jobs, "the run"), (checks, "the pull request's checks")):
            if len([row for row in rows if row.name == name]) != 1:
                # Quoted as JSON, so a name cannot put control characters on a terminal.
                raise ValueError(f"the required job {json.dumps(name)} is not in {place} exactly once")
        job, = [row for row in jobs if row.name == name]
        check, = [row for row in checks if row.name == name]
        if (job.passed is not True or check.passed is not True
                or not job.identity or job.identity != check.identity or job.identity in seen):
            raise ValueError("required check does not match a distinct successful job")
        seen.add(job.identity)
