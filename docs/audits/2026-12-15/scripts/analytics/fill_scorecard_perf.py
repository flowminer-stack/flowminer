"""Fill the timing cells of analytics-scorecard.md from the raw timing files.

The scorecard template uses tokens like ``{{s:variants}}`` (sepsis) and
``{{b:variants}}`` (BPIC2019), named after the endpoint labels in
time_endpoints.py. Each token becomes "cold / warm p95" in seconds, or the
failure status. ``{{table}}`` becomes the full per-endpoint timing table.

    python fill_scorecard_perf.py scorecard.template.md \
        timing_isolated_sepsis.jsonl timing_isolated_bpic2019.jsonl > analytics-scorecard.md
"""

from __future__ import annotations

import json
import re
import sys

COLD_BUDGET_S = 15.0
WARM_BUDGET_S = 3.0


def load(path: str) -> dict[str, dict]:
    out = {}
    with open(path) as fh:
        for line in fh:
            r = json.loads(line)
            out[r["endpoint"]] = r
    return out


def fmt_s(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x:.2f}" if x < 10 else f"{x:.0f}"


def cell(rec: dict | None) -> str:
    if rec is None:
        return "not run"
    cold = rec["cold"]
    status = cold["status"]
    if status == "timeout":
        return "timeout (over)"
    if status == "oom-killed":
        return "OOM-killed (over)"
    if status != 200:
        return f"HTTP {status}" if isinstance(status, int) else str(status)
    warm = rec["warm"]["p95"]
    flag = ""
    if cold["seconds"] > COLD_BUDGET_S or (warm is not None and warm > WARM_BUDGET_S):
        flag = " (over)"
    return f"{fmt_s(cold['seconds'])} / {fmt_s(warm)}{flag}"


def table(sepsis: dict, bpic: dict) -> str:
    names = list(dict.fromkeys(list(sepsis) + list(bpic)))
    lines = [
        "| Endpoint | Sepsis cold s | Sepsis warm p50 / p95 s | BPIC2019 cold s | BPIC2019 warm p50 / p95 s | BPIC2019 backend memory after cold call (MiB) | Note |",
        "|---|---|---|---|---|---|---|",
    ]
    for n in names:
        s, b = sepsis.get(n), bpic.get(n)

        def cold(r):
            if r is None:
                return "not run"
            st = r["cold"]["status"]
            return fmt_s(r["cold"]["seconds"]) if st == 200 else f"{st} after {fmt_s(r['cold']['seconds'])}"

        def warm(r):
            if r is None or r["warm"]["p50"] is None:
                return "n/a"
            return f"{fmt_s(r['warm']['p50'])} / {fmt_s(r['warm']['p95'])}"

        note = ""
        for r in (s, b):
            if r and r["cold"]["status"] != 200 and r["cold"]["detail"]:
                note = r["cold"]["detail"].replace("|", "/")[:90]
        lines.append(
            f"| {n} | {cold(s)} | {warm(s)} | {cold(b)} | {warm(b)} | "
            f"{b['mem_after_cold_mib'] if b else 'n/a'} | {note} |"
        )
    return "\n".join(lines)


def main() -> None:
    template, sepsis_path, bpic_path = sys.argv[1:4]
    sepsis, bpic = load(sepsis_path), load(bpic_path)
    text = open(template).read()
    text = text.replace("{{table}}", table(sepsis, bpic))
    text = re.sub(r"\{\{s:([^}]+)\}\}", lambda m: cell(sepsis.get(m.group(1))), text)
    text = re.sub(r"\{\{b:([^}]+)\}\}", lambda m: cell(bpic.get(m.group(1))), text)
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
