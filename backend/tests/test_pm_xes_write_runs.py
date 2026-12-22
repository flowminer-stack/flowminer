"""write_xes turns runs of traces into XML on all cores and writes them in
order. A run with a cell that needs Python (a bool or a number in an
object column) is written by the calling thread instead. Either way the
document must be the one a single pass gives: the traces of the log, one
after another."""

import numpy as np
import pandas as pd

from app.services.pm import log as pml


def _log(n_cases: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(n_cases):
        for j in range(int(rng.integers(1, 40))):
            rows.append((f"case {c:05d}", rng.choice(["a", "b & c", "ü<ber>", 'q"uote', "é\x01x"]), c * 1000 + j))
    df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "t"])
    df["time:timestamp"] = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    n = len(df)
    df["cost"] = rng.normal(size=n)
    df.loc[df.index[::7], "cost"] = np.nan
    df["count"] = rng.integers(0, 9, n)
    df["org:resource"] = [None if i % 11 == 0 else f"user {i % 13}" for i in range(n)]
    df["case:region"] = ["north" if int(c[5:]) % 2 else "söuth" for c in df["case:concept:name"]]
    # An object column with a few cells that are not str: only some runs have them.
    mixed = np.array([f"m{i % 5}" for i in range(n)], dtype=object)
    for i in range(0, n, 3001):
        mixed[i] = [True, 7, 2.5][(i // 3001) % 3]
    df["mixed"] = mixed
    return df


def _traces(path) -> bytes:
    raw = path.read_bytes()
    return raw[raw.index(b"\t<trace>"):raw.rindex(b"</log>")]


def test_runs_join_to_the_document_of_one_pass(tmp_path):
    df = _log(1500, 1)
    assert len(df) > 20_000  # several runs of 4096 rows
    pml.write_xes(df, tmp_path / "whole.xes")
    whole = _traces(tmp_path / "whole.xes")
    # The same log a few cases at a time: every file is one run.
    cases = df["case:concept:name"].to_numpy()
    firsts = np.flatnonzero(np.r_[True, cases[1:] != cases[:-1]])
    parts = []
    for k in range(0, len(firsts), 50):
        lo = firsts[k]
        hi = firsts[k + 50] if k + 50 < len(firsts) else len(df)
        pml.write_xes(df.iloc[lo:hi].reset_index(drop=True), tmp_path / "part.xes")
        parts.append(_traces(tmp_path / "part.xes"))
    assert b"".join(parts) == whole
    assert whole.count(b"<trace>") == 1500 and whole.count(b"<event>") == len(df)


def test_rows_not_grouped_by_case(tmp_path):
    df = _log(400, 2)
    shuffled = df.sample(frac=1.0, random_state=3).reset_index(drop=True)
    pml.write_xes(shuffled, tmp_path / "shuffled.xes")
    # Cases in order of first appearance, rows in frame order within a case.
    first = pd.factorize(shuffled["case:concept:name"])[0]
    grouped = shuffled.iloc[np.argsort(first, kind="stable")].reset_index(drop=True)
    pml.write_xes(grouped, tmp_path / "grouped.xes")
    assert (tmp_path / "shuffled.xes").read_bytes() == (tmp_path / "grouped.xes").read_bytes()
    back = pml.read_xes(str(tmp_path / "shuffled.xes"))
    assert len(back) == len(df)


def _copied(s: pd.Series):
    """What write_xes handed to Rust for a numeric or date column before it
    stopped copying plain numpy columns."""
    missing = s.isna().to_numpy()
    if pd.api.types.is_bool_dtype(s.dtype):
        return "bool", s.fillna(False).astype(bool).to_numpy(), missing
    if pd.api.types.is_integer_dtype(s.dtype):
        return "int", s.fillna(0).astype("int64").to_numpy(), missing
    if pd.api.types.is_float_dtype(s.dtype):
        return "float", s.astype("float64").to_numpy(), None
    naive = s.dt.tz_convert("UTC").dt.tz_localize(None) if s.dt.tz is not None else s
    return "date", naive.to_numpy(dtype="datetime64[ns]").view("int64"), missing


def test_numeric_and_date_columns_handed_over_without_a_copy_are_the_same_arrays():
    stamps = pd.to_datetime([0, 1_600_000_000_123_456_789, None, -5], unit="ns")
    series = [
        pd.Series([True, False, True]),
        pd.Series([True, None, False], dtype="boolean"),
        pd.Series([1, -2, 3]),
        pd.Series([1, 2, 3], dtype="int32"),
        pd.Series([1, 2, 255], dtype="uint8"),
        pd.Series([1, None, 3], dtype="Int64"),
        pd.Series([1.5, np.nan, -0.0]),
        pd.Series([1.5, 2.5], dtype="float32"),
        pd.Series([1.5, None], dtype="Float64"),
        pd.Series(stamps),
        pd.Series(stamps).dt.tz_localize("UTC"),
        pd.Series(stamps).dt.tz_localize("UTC").dt.tz_convert("Europe/Berlin"),
        pd.Series(stamps).dt.tz_localize("UTC").dt.tz_convert("Asia/Kolkata").astype("datetime64[ms, Asia/Kolkata]"),
        pd.Series(stamps).astype("datetime64[s]"),
        pd.DataFrame({"a": stamps, "b": stamps})["b"],  # a column of a 2-d block
        pd.DataFrame({"a": [1, 2], "b": [3, 4]})["b"],
    ]
    for s in series:
        kind, data, missing = pml._column_for_xes(s)
        want_kind, want, want_missing = _copied(s)
        assert kind == want_kind, s.dtype
        assert data.dtype == want.dtype and data.flags.c_contiguous, s.dtype
        assert np.array_equal(data, want, equal_nan=kind == "float"), s.dtype
        assert (missing is None) == (want_missing is None)
        if missing is not None:
            assert np.array_equal(missing, want_missing)


def test_an_error_in_a_late_run_is_raised(tmp_path):
    import pytest

    df = _log(600, 4)
    bad = df["concept:name"].to_numpy().copy()
    bad[len(bad) - 3] = "lone \ud800 surrogate"
    df["concept:name"] = bad
    with pytest.raises(ValueError, match="surrogate"):
        pml.write_xes(df, tmp_path / "bad.xes")


def test_in_memory_document_is_the_file(tmp_path):
    import flowminer_accel as rs

    df = _log(700, 5)[["case:concept:name", "concept:name", "count"]]
    starts = np.flatnonzero(np.r_[True, df["case:concept:name"].to_numpy()[1:] != df["case:concept:name"].to_numpy()[:-1]])
    cols = [
        ("case:concept:name", "obj", df["case:concept:name"].to_numpy(), None),
        ("concept:name", "obj", df["concept:name"].to_numpy(), None),
        ("count", "int", df["count"].to_numpy(), np.zeros(len(df), dtype=bool)),
    ]
    in_memory = rs.xes_write(len(df), starts.tolist(), cols)
    rs.xes_write(len(df), starts.tolist(), cols, str(tmp_path / "f.xes"))
    assert in_memory == (tmp_path / "f.xes").read_bytes()
    assert in_memory.endswith(b"</log>\n") and in_memory.count(b"<trace>") == 700
