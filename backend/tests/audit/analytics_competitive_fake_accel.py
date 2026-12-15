"""A numpy stand-in for ``flowminer_accel.compute_transitions``.

The shared stack runs the Rust accelerator; the test venv does not. Several
competitive endpoints take a different code path when the accelerator is
present (``app.services.transition_cache.get_transitions`` returns data
instead of ``None``). This module reproduces the Rust function's contract
(``backend/rust_accel/src/lib.rs``, ``compute_transitions``) so the tests can
exercise that path without the compiled module:

* rows are ordered by case code, then timestamp, then original row index;
* every output array is in original row order;
* the last event of a case gets next_act -1, next_ts 0, duration 0 and
  is_last True.
"""

from __future__ import annotations

import numpy as np


class FakeAccel:
    @staticmethod
    def compute_transitions(case_codes, act_codes, ts_ns):
        case_codes = np.asarray(case_codes)
        act_codes = np.asarray(act_codes)
        ts_ns = np.asarray(ts_ns, dtype=np.int64)
        n = len(case_codes)
        order = np.lexsort((np.arange(n), ts_ns, case_codes)).astype(np.int32)
        next_act = np.zeros(n, dtype=np.int32)
        next_ts = np.zeros(n, dtype=np.int64)
        duration = np.zeros(n, dtype=np.int64)
        is_last = np.zeros(n, dtype=bool)
        for i in range(n):
            cur = order[i]
            if i + 1 < n and case_codes[order[i + 1]] == case_codes[cur]:
                nxt = order[i + 1]
                next_act[cur] = act_codes[nxt]
                next_ts[cur] = ts_ns[nxt]
                duration[cur] = ts_ns[nxt] - ts_ns[cur]
            else:
                next_act[cur] = -1
                is_last[cur] = True
        return {
            "sorted_idx": order,
            "next_act_code": next_act,
            "next_ts_ns": next_ts,
            "duration_ns": duration,
            "is_last": is_last,
        }


def enable_fake_accel(monkeypatch) -> None:
    """Make ``get_transitions`` behave as it does on the stack."""
    from app.services import transition_cache

    monkeypatch.setattr(transition_cache, "_rs", FakeAccel)
    monkeypatch.setattr(transition_cache, "_RUST_OK", True)
    transition_cache.clear_cache()
