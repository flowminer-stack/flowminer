# Removing pm4py from the production stack

Decided 2026-12-21. Long-lived branch `feat/rust-core`, merged into main later as one piece.

## Rules for every track

- App code (`backend/app/**`) must not import pm4py when the branch is done. pm4py stays a
  dev/test dependency, used as a parity oracle only (`backend/tests/pm_parity/oracle.py`).
- Port only what the app calls. Anything of pm4py the app doesn't use is out of scope.
- Algorithmic work goes in the Rust crate (`backend/rust_accel`). The data classes live in
  `backend/app/services/pm/objects.py`, and short vectorised pandas glue can stay in Python.
  No loops over events or cases in Python.
- No Python fallback. The Rust extension is required.
- Licensing. pm4py is AGPL-3.0 and FlowMiner is MIT. Do not copy or translate pm4py source
  line by line. Implement from the published algorithm and from black-box comparison with
  pm4py output. Reading pm4py docs, signatures and outputs is fine.
- Parity. Each ported function gets a test in `backend/tests/pm_parity/` that runs pm4py
  2.7.22.4 and our version on the same input and compares. Exact equality where pm4py is
  deterministic. Where pm4py uses random names (uuid transition names), compare with
  `net_signature`. Where exact parity is impossible or undesirable, say so in the test and
  in the track report, and compare what the app shows (the numbers or graph it renders).

## Layout

| Area | Python | Rust |
|---|---|---|
| shared types | `app/services/pm/objects.py` | `rust_accel/src/net.rs` |
| discovery, BPMN, PNML | `pm/discovery.py`, `pm/bpmn.py` | `src/discovery/` |
| conformance | `pm/conformance.py` | `src/conformance/` |
| OCEL | `pm/ocel.py` | `src/ocel/` |
| logs, org, declarative, ILP, clustering, features, correlation | `pm/log.py`, `pm/advanced.py` | `src/misc/` |

Each Rust area registers its functions in its own `mod.rs::register`, so tracks never edit
`lib.rs`.

## After the tracks merge

- Remove the pm4py fallbacks from `app/services/rust_accel.py` and make the import hard.
- Move pm4py out of `requirements.txt` into a dev requirements file; CI installs both, the
  Dockerfile only the production set.
- Grep `backend/app` for `pm4py`; the count must be zero.
