"""The dispatcher's range verdict travels separately from member output.

The private attempt owns the verdict and the two publication digests. A
saved copy repeats those facts with the accepted marker. For a legacy run
without attempts the registry pins the digest of the whole saved receipt.
"""
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import attempts as A
import reports

FILE = "report-scan.json"
PASS = re.compile(r"secret-scan pass [0-9]+ commits, [0-9]+ allowed")
SCAN_PASS = re.compile(r"secret-scan pass (?:[0-9]+ commits|tree), [0-9]+ allowed\b")


def packaged(man):
    meta = man.get("run")
    return isinstance(meta, dict) and meta.get("packaged_by") == "qargi local run"


def quotes(text, recorded):
    checked = False
    found = []
    for line in text.splitlines():
        if re.match(r"^#+\s", line):
            checked = bool(re.match(r"^#+\s+checked\b", line, re.I))
        elif checked:
            if recorded is not None:
                # Count every occurrence, even conflicting claims within prose.
                for m in re.finditer(r"SECRET_SCAN=(?:secret-scan )?|secret-scan (?:pass|fail)\b", line):
                    found.append(line[m.start():].removeprefix("SECRET_SCAN="))
                    A.need(len(found) == 1, "quote the SECRET_SCAN= line from dispatch.json once under # Checked")
            else:
                quote = line.lstrip(" \t>-*+`")
                if quote.startswith(("SECRET_SCAN=", "secret-scan pass ", "secret-scan fail")):
                    found.append(quote.removeprefix("SECRET_SCAN="))
    if recorded is not None:
        A.need(len(found) == 1 and found[0].startswith(recorded),
               "quote the SECRET_SCAN= line from dispatch.json once under # Checked")
    A.need(all(SCAN_PASS.match(line) for line in found), "the secret scan under # Checked did not pass")


def dispatch(run, required):
    path = os.path.join(run, "dispatch.json")
    if not required and not os.path.lexists(path):
        return None
    doc = reports.document(path)
    if required or "secret_scan" in doc or "report_attempt" in doc:
        verdict = doc.get("secret_scan")
        A.need(isinstance(verdict, str) and PASS.fullmatch(verdict),
               "the secret scan recorded in dispatch.json did not pass")
        return doc


def publication(man, text, verdict):
    return dict(secret_scan=verdict, report_sha256=A.digest(text.encode()), manifest_sha256=A.digest(A.encode(man)))


def check_product(selected, man, scan, branch, sha, run_id):
    A.need(selected and selected[0] == "report.md" and packaged(man) and man["run"].get("id") == run_id,
           "packaged report or manifest missing or mismatched")
    text = selected[1]
    reports.consistent(text, man)
    A.need(man.get("base") == dict(branch=branch, sha=sha), "report does not match prepared base")
    verdict = scan["secret_scan"]
    A.need(publication(man, text, verdict) == scan, "report or manifest changed after dispatch")
    gates = man.get("gates")
    A.need(isinstance(gates, list) and len(gates) == 1 and isinstance(gates[0], dict)
           and gates[0].get("result") == "pass" and type(gates[0].get("exit_code")) is int
           and gates[0]["exit_code"] == 0 and gates[0].get("name") == "secret-scan"
           and gates[0].get("verdict_line") == verdict
           and str(gates[0].get("command")).endswith(" --range " + sha + "..HEAD"),
           "manifest secret scan conflicts with dispatch")
    quotes(text, verdict)


def live(doc, scan):
    A.need(doc.get("outcome") == "ok" and doc.get("report_sha256") == scan["report_sha256"]
           and doc["secret_scan"] == scan["secret_scan"], "dispatch.json disagrees with the report scan")


def product(out):
    return reports.discover(out), reports.document(os.path.join(out, "manifest.json"))


def ordinary(root, pair):
    """An external report may arrive before its manifest, but never as a package."""
    out = os.path.join(root, "out")
    selected = pair[0] if pair else reports.discover(out)
    A.need(selected and selected[1].strip(), "missing read-only report")
    path = os.path.join(out, selected[0][:-len("report.md")] + "manifest.json")
    if pair or os.path.lexists(path):
        man = pair[1] if pair else reports.document(path)
        A.need(not packaged(man), "packaged report has no private scan binding, re-prepare")
        reports.consistent(selected[1], man)
    quotes(selected[1], None)


def lifecycle(record, root, *, stage=False, pair=None):
    """Validate on staging, recovery and review. Never use a receipt in scratch."""
    a = record["attempts"][-1]
    d = a["dispatch"]
    scan = (d or {}).get("report_scan")
    if root != record["run"]:
        A.need(not os.path.lexists(os.path.join(root, "dispatch.json")), "unexpected saved dispatch.json")
    if not scan:
        # No dispatch is the external review-save path. An unbound historical
        # dispatch cannot establish that the scan was optional.
        A.need(d is None or d.get("report_scan_required") is False,
               "dispatch has no private report scan binding, re-prepare")
        if root == record["run"]:
            A.need(dispatch(root, False) is None, "dispatch has no private report scan binding")
        A.need(not os.path.lexists(os.path.join(root, FILE)), "unexpected report receipt")
        ordinary(root, pair)
    p = record["prepared"]
    run = record["run"]
    if root == run and scan:
        doc = dispatch(run, True)
        live(doc, scan)
        A.need(type(doc.get("report_attempt")) is int and doc["report_attempt"] == a["n"],
               "dispatch report belongs to another attempt")
    elif root != run:
        nonce = a["save_nonce"] if stage else (a["verified"] or {}).get("nonce")
        A.need(nonce is not None and a["save_nonce"] == nonce, "no accepted report generation")
        marker = A.Store._marker(record, a["n"], nonce)
        fd = A.directory(root)
        try:
            A.need(A.read_at(fd, "attempt", 96, 0o600) == marker, "report generation mismatch")
            if not scan:
                return
            receipt = A.encode(dict(scan, base_sha=p["base_sha"], attempt=a["n"],
                                    identity=p["identity"], generation=nonce))
            if stage:
                A.atomic(fd, FILE, receipt)
            else:
                A.need(A.read_at(fd, FILE, 2048, 0o600) == receipt, "saved report scan mismatch")
        finally:
            os.close(fd)
    if scan:
        out = os.path.join(root, "out")
        check_product(*(pair or product(out)), scan, p["base"], p["base_sha"], os.path.basename(run))


def legacy_refs(root):
    return reports.read(os.path.join(root, "refs.before"), A.MAX_REFS)


def legacy_base(root, branch):
    refs = legacy_refs(root).decode().splitlines()
    ref = "refs/heads/" + branch
    for side in ("local", "remote"):
        values = [w[2] if side == "local" else w[1] for w in map(str.split, refs)
                  if len(w) == 3 and w[0] == side and w[1 if side == "local" else 2] == ref]
        if values:
            A.need(len(values) == 1 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", values[0]),
                   "ambiguous legacy report base")
            return values[0]
    raise A.Refuse("legacy report has no recorded base")


def legacy_attempt(doc, man):
    # Before numbered attempts the dispatcher and manifest shared a start timestamp.
    if "report_attempt" in doc:
        attempt = doc["report_attempt"]
        A.need(A.integer(attempt), "invalid legacy report attempt")
    else:
        attempt = doc.get("started")
        A.stamp(attempt)
        A.need(attempt == man["run"].get("started"), "missing legacy report start")
    return attempt


def pinned_scan(row, root, man):
    """Only the registry can authorize a saved legacy receipt."""
    pin = row.get("report_scan_sha256")
    A.need(isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin), "invalid legacy report pin")
    A.need(not os.path.islink(root) and not os.path.lexists(os.path.join(root, "dispatch.json")),
           "unexpected saved report location or dispatch.json")
    receipt = reports.read(os.path.join(root, FILE), 2048)
    A.need(A.digest(receipt) == pin, "unaccepted legacy report generation")
    scan = A.decode(receipt)
    A.shape(scan, "secret_scan report_sha256 manifest_sha256 base_sha attempt run generation")
    sha = scan.pop("base_sha")
    attempt = scan.pop("attempt")
    generation = scan.pop("generation")
    A.need(isinstance(generation, str) and re.fullmatch("[0-9a-f]{32}", generation)
           and scan.pop("run") == os.path.basename(row["run"])
           and sha == legacy_base(root, row["base"]), "legacy report base or run mismatch")
    A.need(isinstance(scan["secret_scan"], str) and PASS.fullmatch(scan["secret_scan"]),
           "invalid legacy report verdict")
    if isinstance(attempt, str):
        A.stamp(attempt)
        A.need(packaged(man) and attempt == man["run"].get("started"), "legacy report start mismatch")
    else:
        A.need(A.integer(attempt), "invalid legacy report attempt")
    return (scan, sha, attempt), receipt


def legacy_live(row, root, selected, man, doc):
    A.need(selected and packaged(man), "missing packaged report or manifest")
    scan = publication(man, selected[1], doc["secret_scan"])
    live(doc, scan)
    sha = legacy_base(root, row["base"])
    attempt = legacy_attempt(doc, man)
    receipt = None
    if "report_scan_sha256" in row:
        accepted = os.path.join(A.paths.state(), "runs", os.path.basename(row["run"]))
        expected, receipt = pinned_scan(row, accepted, man)
        A.need((scan, sha, attempt) == expected, "legacy report changed since verification")
    check_product(selected, man, scan, row["base"], sha, os.path.basename(row["run"]))
    return (scan, sha, attempt), receipt


def legacy(row, root, *, stage=False, pair=None):
    """Check a staged or saved copy against the original dispatch or the registry pin."""
    out = os.path.join(root, "out")
    A.need(not os.path.islink(out), "linked output directory")
    run = row["run"]
    pinned = "report_scan_sha256" in row
    if pair is None:
        man_path = os.path.join(out, "manifest.json")
        man = reports.document(man_path) if os.path.lexists(man_path) else {}
    else:
        man = pair[1]
    if stage:
        # A plain copy would give a multiply linked snapshot a single name.
        # Stage exactly the bytes checked at the source, including on repeat saves.
        refs = legacy_refs(run)
        fd = A.directory(root)
        try:
            A.atomic(fd, "refs.before", refs)
        finally:
            os.close(fd)
        doc = dispatch(run, packaged(man) or pinned)
        if not doc:
            ordinary(root, pair)
            return ""
        (scan, sha, attempt), receipt = legacy_live(row, root, reports.discover(out), man, doc)
        # An interruption after the exchange must leave the registry pin valid.
        # Reuse the bytes checked against that pin without reopening the receipt.
        if receipt is None:
            receipt = A.encode(dict(scan, base_sha=sha, run=os.path.basename(run),
                                    attempt=attempt, generation=uuid.uuid4().hex))
        A.need(len(receipt) <= 2048, "oversized legacy report receipt")
        fd = A.directory(root)
        try:
            A.atomic(fd, FILE, receipt)
        finally:
            os.close(fd)
        return A.digest(receipt)
    if not pinned and not packaged(man) and not os.path.lexists(os.path.join(root, FILE)):
        A.need(not os.path.lexists(os.path.join(root, "dispatch.json")), "unexpected saved dispatch.json")
        if row.get("class") == "read-only":
            ordinary(root, pair)
        return
    (scan, sha, _), _ = pinned_scan(row, root, man)
    selected = pair[0] if pair else reports.discover(out)
    check_product(selected, man, scan, row["base"], sha, os.path.basename(run))


def preflight(row, root):
    """Check both sides of a legacy report replacement before publishing diagnostics."""
    saved = os.path.join(A.paths.state(), "runs", os.path.basename(row["run"]))
    if os.path.lexists(saved) or "report_scan_sha256" in row:
        legacy(row, saved)
    if root != saved:
        selected = reports.require_report(os.path.join(root, "out"))
        path = os.path.join(root, "out", selected[0].removesuffix("report.md") + "manifest.json")
        man = reports.document(path) if os.path.lexists(path) else {}
        doc = dispatch(root, packaged(man) or "report_scan_sha256" in row)
        if doc:
            legacy_live(row, root, selected, man, doc)
        else:
            ordinary(root, None)


def visible(selected, doc):
    """The report against the verdict in dispatch.json, which its member can read as well."""
    if doc and "report_sha256" in doc:
        A.need(selected and doc["report_sha256"] == A.digest(selected[1].encode()), "report changed after dispatch")
    if selected:
        quotes(selected[1], doc["secret_scan"] if doc else None)
    else:
        A.need(not doc, "missing report for recorded secret scan")


def check(out, row, selected, man, *, member=False):
    """MEMBER is the caller's word that a started member checks its own run. The member sandbox masks the lead's private record from it, so this
    reads none and accepts nothing on the lead's behalf. A record that is missing or unreadable never selects this path: without MEMBER it is a refusal."""
    root = os.path.dirname(os.path.abspath(out))
    saved = os.path.dirname(root) == os.path.realpath(os.path.join(A.paths.state(), "runs"))
    wants = packaged(man)
    if member:
        A.need(not saved, "a saved copy is the lead's to check")
        visible(selected, dispatch(root, wants or "report_scan_sha256" in row))
        return
    if saved:
        A.need(os.path.abspath(out) == os.path.join(root, "out") and not os.path.islink(root) and row,
               "unknown saved report")
    if "lifecycle" in row:
        store = A.Store(row["run"])
        record = store.show()
        if A.review_attempt(record, row):
            A.need(saved or os.path.abspath(out) == store.run + "/out", "unexpected report location")
            lifecycle(record, root, pair=(selected, man))
            return
        A.need(not wants, "packaged report has no private scan binding, re-prepare")
    if saved:
        if "lifecycle" not in row:
            legacy(row, root, pair=(selected, man))
        else:
            A.need(not wants and not os.path.lexists(os.path.join(root, FILE)), "missing private report scan")
        if not wants and selected:
            quotes(selected[1], None)
        return
    pinned = "report_scan_sha256" in row
    doc = dispatch(root, wants or pinned)
    if doc and "lifecycle" in row:
        raise A.Refuse("dispatch has no private report scan binding")
    if doc and row:
        legacy_live(row, root, selected, man, doc)
        return
    visible(selected, doc)


if __name__ == "__main__":
    try:
        action, root = sys.argv[1:]
        if action == "refs":
            sys.stdout.buffer.write(legacy_refs(root))
        else:
            row = A.decode(sys.stdin.buffer.read(A.MAX_RECORD + 1))
            if action == "preflight":
                preflight(row, root)
            else:
                print(legacy(row, root, stage=action == "stage") or "")
    except (A.Refuse, KeyError, ValueError, TypeError, OSError) as e:
        sys.exit("qargi: cannot verify legacy report scan: %s" % e)
