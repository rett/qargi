# Errata of the check-record/1 conformance suite

The suite is `fixtures-plan.md` (revision 2, frozen) run against `spec.md` (revision 2, frozen). An erratum here changes how the suite reads or reports a fixture. It never changes a frozen file.

Rules for every entry:

- It names the frozen text it narrows.
- It states that it adds no new pass path: after the erratum, every run that the frozen text called not conformant is still not conformant, or is reported as `conformant without sandbox`, which does not qualify an implementation to write records that CI accepts.
- Errata only narrow. A widening needs a revision of the spec and of the plan.
- This file has its own sha256 in `ERRATA.sha256`. A change to an entry changes the hash, and the owners of the suite review both together.

## E1 (R1): a host that cannot overlay

Agreed with the lead of the second implementation on 2026-12-10.

**Frozen text it narrows.** `fixtures-plan.md` section 1, the bullet "Sandbox capability": "Fixtures run under `default` need unprivileged user, mount, pid and network namespaces. On a machine without them those fixtures are reported `skip`, and the suite's result reads 'conformant without sandbox'." The bullet names missing namespaces as the one cause of a capability skip. This erratum extends the clause to a host that has namespaces but cannot make an overlay bind (fixture Z05 and the profile `cache-ov` of section 12), and it fixes what "every sandbox fixture ran" means. It narrows the result `conformant`: a run that was `conformant` under the frozen text can be `conformant without sandbox` under this erratum (never the reverse).

**Conditions**, all binding:

1. A skip for want of overlay is decided by a capability probe, a real overlay bind under bwrap, never by a version string. The skip line prints the probe's reason: `skip Z05: bwrap cannot overlay (probe: <stderr>)`. Namespaces blocked by AppArmor or by a sysctl fall under the existing namespace clause, with the probe's reason in the skip line.
2. On such a host an implementation refuses a run whose profile needs an overlay: exit 2, no ledger change, no degraded bind (ro, rw or none) in its place (the no-fallback rule of T19). A new fixture checks this. It is scored where the implementation documents a way to make overlay unavailable (qargi: a test-only switch that forces the overlay probe to fail).
3. "Every sandbox fixture ran" means zero skips in groups Z and T and in every fixture that uses a sandbox profile. One overlay skip gives `conformant without sandbox`.
4. This file has its own sha256 in `ERRATA.sha256`. Each erratum names the frozen text it narrows and states that it adds no new pass path. Errata only narrow; a widening needs a revision.

**No new pass path.** Before the erratum, a host without overlay either failed Z05 (`not ok`) or, if its implementation skipped the fixture, reported `conformant` with a skipped sandbox fixture. After it, such a host reports `skip` with the probe's reason and the result is `conformant without sandbox` at best. No fixture that failed before passes now, no skip that counted before stops counting, and the result that qualifies an implementation (`conformant`, with every sandbox fixture run) needs strictly more than before.

Where the harness realises it: `lib.sh` (`cr_probe`, `need_overlay`, `skip_cap`) and `run.sh` (the final line). The reading of skips the frozen text leaves open is in `README.md`, section "Skips and the result".
