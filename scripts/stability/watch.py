"""Poll a few cheap endpoints while a failure is injected, and print a timeline.

Every --interval seconds it calls each --path (GET, with the token) with a
short timeout and prints one line per round: elapsed seconds, then
status/latency per path. A summary at the end gives, per path, the longest
stall, the error count and when it last failed, which is the recovery time.

    python scripts/stability/watch.py --base-url http://localhost:3100 \\
        --token "$TOKEN" --duration 90 --path /health --path /api/v1/auth/me \\
        --path /api/v1/projects

Uses httpx.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import time

import httpx


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--token", default="")
    ap.add_argument("--path", action="append", default=[])
    ap.add_argument("--duration", type=float, default=60)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--timeout", type=float, default=10.0)
    args = ap.parse_args()
    paths = args.path or ["/health"]
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    client = httpx.Client(base_url=args.base_url.rstrip("/"), headers=headers, timeout=args.timeout)

    def hit(path: str) -> tuple[str, float]:
        t = time.time()
        try:
            r = client.get(path)
            return str(r.status_code), time.time() - t
        except httpx.TimeoutException:
            return "TIMEOUT", time.time() - t
        except httpx.HTTPError as exc:
            return type(exc).__name__, time.time() - t

    stats = {p: {"worst": 0.0, "errors": 0, "last_error_t": None} for p in paths}
    start = time.time()
    with cf.ThreadPoolExecutor(len(paths)) as pool:
        while time.time() - start < args.duration:
            t0 = time.time()
            results = list(pool.map(hit, paths))
            el = t0 - start
            cells = []
            for p, (code, lat) in zip(paths, results):
                s = stats[p]
                s["worst"] = max(s["worst"], lat)
                if not code.startswith("2"):
                    s["errors"] += 1
                    s["last_error_t"] = round(el, 1)
                cells.append(f"{p}={code}/{lat:.2f}s")
            print(f"t={el:6.1f}s  " + "  ".join(cells), flush=True)
            time.sleep(max(0.0, args.interval - (time.time() - t0)))
    print("summary:")
    for p, s in stats.items():
        print(f"  {p}: worst {s['worst']:.2f}s, errors {s['errors']}, last error at t={s['last_error_t']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
