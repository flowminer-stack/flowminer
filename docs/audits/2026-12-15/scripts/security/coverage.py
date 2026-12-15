"""Turn the security sweep's JSON lines into the coverage tables in security.md.

Run the sweep with an output directory, then this script on that directory:

    cd backend
    FM_SECURITY_SWEEP_OUT=/tmp/sweep <the usual pytest env> python -m pytest -q \
        tests/audit/test_security_tenant_sweep.py tests/audit/test_security_roles.py
    python ../docs/audits/2026-12-15/scripts/security/coverage.py /tmp/sweep > /tmp/coverage.md

The output has three sections: the summary counts, the tenant isolation table
(one row per operation, with the outsider, mixed and teammate outcomes) and the
role matrix (one row per write operation).
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path


def load(directory: Path, name: str) -> list[dict]:
    path = directory / f"{name}.jsonl"
    if not path.exists():
        return []
    rows: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        row = json.loads(line)
        rows[row["op"]] = row  # last run wins
    return list(rows.values())


def short(note: str) -> str:
    return note.split(":")[0] if note.startswith("X-") else ("checked" if note else "")


def main(directory: Path) -> None:
    owner = {r["op"]: r for r in load(directory, "owner")}
    mixed = {r["op"]: r for r in load(directory, "mixed")}
    personal = {r["op"]: r for r in load(directory, "personal")}
    no_id = {r["op"]: r for r in load(directory, "no-id")}
    roles = load(directory, "roles")

    print("### Summary\n")
    for title, rows in (("Outsider with the owner's ids", owner), ("Own project plus the owner's ids", mixed),
                        ("Teammate on the owner's personal resources", personal),
                        ("Operations without ids (canary check)", no_id)):
        counts = collections.Counter(r["class"] for r in rows.values())
        print(f"- {title}: {len(rows)} operations; " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    viewer_writes = sum(1 for r in roles if r["is_write"] and (r["viewer_changed"] or r["viewer"] < 300))
    print(f"- Role matrix: {len(roles)} non-GET operations; {sum(r['is_write'] for r in roles)} are writes; "
          f"the viewer completes {viewer_writes} of them\n")

    print("### Tenant isolation, per operation\n")
    print("Outcome codes: `denied` (refused, nothing changed, control call got a different answer), "
          "`denied-unverified` (refused, but the control call was refused the same way), "
          "`read-leak`, `write-leak`, `review-2xx` (2xx without the owner's data, reviewed by hand), "
          "`clean` (no-id operations: no owner data came back). Status codes are outsider / control.\n")
    print("| Operation | Outsider | Mixed ids | Teammate (personal) | Note |")
    print("|---|---|---|---|---|")
    for op in sorted(set(owner) | set(no_id), key=lambda k: (k.split(" ", 1)[1], k)):
        o = owner.get(op) or no_id.get(op)
        cell = f"{o['class']} ({o['outsider']}/{o['control'] if o['control'] is not None else '-'})"
        m = mixed.get(op)
        mcell = f"{m['class']} ({m['outsider']})" if m else ""
        p = personal.get(op)
        pcell = f"{p['class']} ({p['outsider']})" if p else ""
        notes = {short(x.get("finding", "")) or short(x.get("accepted", "")) for x in (o, m, p) if x}
        notes.discard("")
        print(f"| `{op}` | {cell} | {mcell} | {pcell} | {', '.join(sorted(notes))} |")

    print("\n### Role matrix (viewer vs analyst), write operations\n")
    print("`write` means the analyst's call changed the database or the route writes files or memory. "
          "Status codes are viewer / analyst; `W` marks a call that changed the database.\n")
    print("| Operation | Write? | Viewer | Analyst | Note |")
    print("|---|---|---|---|---|")
    for r in sorted(roles, key=lambda r: (r["op"].split(" ", 1)[1], r["op"])):
        v = f"{r['viewer']}{' W' if r['viewer_changed'] else ''}"
        a = f"{r['analyst']}{' W' if r['analyst_changed'] else ''}"
        print(f"| `{r['op']}` | {'write' if r['is_write'] else 'compute'} | {v} | {a} | {short(r['finding'])} |")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
