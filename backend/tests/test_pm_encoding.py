"""The Rust log encoding against the pandas code it stands in for.

``flowminer_accel.log_factorize_str`` codes a column of Python strs in
place and ``log_case_order`` puts a log in case and time order. Every
caller keeps its pandas path for columns that are not plain str, so the
two must give the same codes: these tests run both and compare.
"""

from __future__ import annotations

import flowminer_accel as rs
import numpy as np
import pandas as pd
import pytest

from app.services import rust_accel as ra
from app.services.pm import conformance as pmc
from app.services.pm import discovery as pmd
from app.services.pm import encoding
from app.services.pm import log as pml

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"

WORDS = ["a", "A", "b", "", " ", "é", "e\u0301", "Zahlung €", "承認", "𝔘", "ab", "a b", "z", "\x7f", "\u0080", "ÿ", "Ā"]


def _log(seed: int, shuffle: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(int(rng.integers(1, 80))):
        t = int(rng.integers(0, 500))
        for _ in range(int(rng.integers(1, 12))):
            t += int(rng.integers(0, 3))  # equal timestamps happen
            rows.append((f"{WORDS[c % len(WORDS)]}-{c}", WORDS[int(rng.integers(0, len(WORDS)))], t, f"r{int(rng.integers(0, 5))}"))
    df = pd.DataFrame(rows, columns=[CASE, ACT, TS, RES])
    df[TS] = pd.to_datetime(df[TS], unit="s", utc=True)
    if shuffle:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    return df


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("sort", [False, True])
def test_factorize_matches_pandas(seed, sort):
    rng = np.random.default_rng(seed)
    values = np.array([WORDS[i] for i in rng.integers(0, len(WORDS), 400)], dtype=object)
    codes, first = rs.log_factorize_str(values, sort)
    ref_codes, ref_uniques = pd.factorize(values, sort=sort)
    assert codes.dtype == np.int32
    assert codes.tolist() == ref_codes.tolist()
    assert values[first].tolist() == ref_uniques.tolist()


@pytest.mark.parametrize("sort", [False, True])
@pytest.mark.parametrize("kind", ["runs", "scattered", "all-distinct"])
def test_factorize_of_a_long_column_matches_pandas(kind, sort):
    # Long enough to be coded in stretches on several cores.
    rng = np.random.default_rng(1)
    n = 400_000
    if kind == "runs":  # like a case column: sorted runs, later blocks repeating earlier ids
        ids = np.repeat(rng.permutation(60_000), 5)[:n]
        ids = np.concatenate([ids[: n // 2], ids[: n - n // 2]])
    elif kind == "scattered":
        ids = rng.integers(0, 5_000, n)
    else:
        ids = rng.permutation(n)
    values = np.array([f"{WORDS[i % len(WORDS)]}{i}" for i in ids.tolist()], dtype=object)
    codes, first = rs.log_factorize_str(values, sort)
    ref_codes, ref_uniques = pd.factorize(values, sort=sort)
    np.testing.assert_array_equal(codes, ref_codes)
    assert values[first].tolist() == ref_uniques.tolist()
    values[n - 7] = None
    assert rs.log_factorize_str(values, sort) is None


def test_factorize_reads_a_strided_view():
    block = np.array([["x", "p"], ["y", "q"], ["x", "r"], ["z", "p"]], dtype=object)
    codes, first = rs.log_factorize_str(block[:, 0], False)
    assert codes.tolist() == [0, 1, 0, 2] and first.tolist() == [0, 1, 3]


@pytest.mark.parametrize(
    "values",
    [
        np.array(["a", None], dtype=object),
        np.array(["a", float("nan")], dtype=object),
        np.array(["a", 1], dtype=object),
        np.array(["a", np.str_("b")], dtype=object),
        np.array([1, 2, 3]),
        ["a", "b"],
    ],
    ids=["none", "nan", "int", "str-subclass", "int-array", "list"],
)
def test_factorize_declines_anything_but_plain_str(values):
    assert rs.log_factorize_str(values, False) is None


def _pandas_only(monkeypatch):
    monkeypatch.setattr(encoding, "column_codes", lambda df, col: None)


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("shuffle", [False, True])
def test_encoders_match_their_pandas_paths(seed, shuffle, monkeypatch):
    df = _log(seed, shuffle)
    fast = (ra._encode(df), pmd._encode(df), pml._encode(df), pmc.encode_log(df),
            pmd.get_start_activities(df), pmd.get_end_activities(df))
    _pandas_only(monkeypatch)
    slow = (ra._encode(df), pmd._encode(df), pml._encode(df), pmc.encode_log(df),
            pmd.get_start_activities(df), pmd.get_end_activities(df))
    for a, b in zip(fast[:3], slow[:3]):
        assert a["act_labels"] == b["act_labels"]
        for key in ("case_codes", "act_codes", "ts_ns"):
            assert a[key].dtype == b[key].dtype
            np.testing.assert_array_equal(a[key], b[key])
    assert fast[3].labels == slow[3].labels and fast[3].case_ids == slow[3].case_ids
    np.testing.assert_array_equal(fast[3].offsets, slow[3].offsets)
    np.testing.assert_array_equal(fast[3].codes, slow[3].codes)
    assert fast[3].offsets.dtype == slow[3].offsets.dtype and fast[3].codes.dtype == slow[3].codes.dtype
    assert list(fast[4].items()) == list(slow[4].items())
    assert list(fast[5].items()) == list(slow[5].items())


def test_encode_log_puts_missing_timestamps_last(monkeypatch):
    df = _log(3)
    df.loc[df.index[::7], TS] = pd.NaT
    fast = pmc.encode_log(df)
    _pandas_only(monkeypatch)
    slow = pmc.encode_log(df)
    np.testing.assert_array_equal(fast.codes, slow.codes)
    assert fast.labels == slow.labels and fast.case_ids == slow.case_ids


def test_shared_encodes_once_and_only_inside_the_block(monkeypatch):
    df = _log(5)
    calls = []
    real = rs.log_factorize_str
    monkeypatch.setattr(encoding._rs, "log_factorize_str", lambda v, s: calls.append(len(v)) or real(v, s))
    with encoding.shared(df):
        a = encoding.column_codes(df, CASE)
        with encoding.shared(df):  # nested on the same frame: same store
            assert encoding.column_codes(df, CASE) is a
        assert encoding.column_codes(df, CASE) is a
        # Another frame object is another log, even with the same content.
        assert encoding.column_codes(df.copy(deep=False), CASE) is not a
    assert encoding.column_codes(df, CASE) is not a
    assert calls == [len(df)] * 3


@pytest.mark.parametrize("seed", range(6))
def test_replay_variants_agree_with_the_per_case_replay(seed):
    df = _log(seed, shuffle=bool(seed % 2))
    net, im, fm = pmd.discover_petri_net_inductive(df, 0.3)
    per_case = pmc.token_based_replay(df, net, im, fm)
    rv = pmc.replay_variants(df, net, im, fm)
    assert rv.case_ids == [t["case_id"] for t in per_case]
    for t, v in zip(per_case, rv.variant_of_case.tolist()):
        row = rv.variants[v]
        assert "activated_transitions" not in row
        for key in row:
            assert row[key] == t[key], key
    assert rv.fitness() == pmc.fitness_from_replay(per_case)
    assert rv.generalization == pmc.generalization_tbr(df, net, im, fm)


@pytest.mark.parametrize("seed", range(4))
def test_sna_and_roles_match_their_pandas_paths(seed, monkeypatch):
    df = _log(seed, shuffle=True)
    fast = [pml.discover_sna(df, k) for k in ("handover", "working_together", "subcontracting")]
    fast.append(pml.discover_organizational_roles(df))
    _pandas_only(monkeypatch)
    slow = [pml.discover_sna(df, k) for k in ("handover", "working_together", "subcontracting")]
    slow.append(pml.discover_organizational_roles(df))
    assert fast == slow


def test_xes_file_and_bytes_read_the_same_and_writing_needs_no_sorted_frame(tmp_path):
    import gzip

    df = _log(2, shuffle=True)  # cases interleaved: the writer groups them
    df["amount"] = np.arange(len(df)) * 1.5
    df.loc[df.index[::5], RES] = None
    path = tmp_path / "log.xes"
    pml.write_xes(df, path)
    raw = path.read_bytes()
    (tmp_path / "log.xes.gz").write_bytes(gzip.compress(raw))
    from_file = pml.read_xes(path)
    pd.testing.assert_frame_equal(from_file, pml.read_xes(raw))
    pd.testing.assert_frame_equal(from_file, pml.read_xes(tmp_path / "log.xes.gz"))
    # The same document as writing the frame sorted by case first.
    order = np.argsort(pd.factorize(df[CASE])[0], kind="stable")
    pml.write_xes(df.iloc[order].reset_index(drop=True), tmp_path / "sorted.xes")
    assert (tmp_path / "sorted.xes").read_bytes() == raw
    assert from_file[CASE].tolist() == df[CASE].to_numpy()[order].tolist()
    assert from_file[ACT].tolist() == df[ACT].to_numpy()[order].tolist()


@pytest.mark.parametrize("ordered", [False, True])
def test_many_distinct_values_are_numbered_like_one_pass(ordered):
    """Past 131,072 distinct texts the stretches of a long column are merged
    in parts by hash, on all cores. The numbering must still be the one of
    a single pass: order of first appearance, or sorted."""
    import flowminer_accel as rs

    rng = np.random.default_rng(11)
    n = 700_000
    ids = rng.integers(0, 400_000, n)
    values = np.array([f"case é{i}" if i % 7 else f"c{i}" for i in ids], dtype=object)
    if ordered:
        values = values[np.argsort(ids, kind="stable")]  # runs of equal ids, like a log sorted by case
    codes, first = rs.log_factorize_str(values, False)
    want_codes, want_uniques = pd.factorize(values)
    assert np.array_equal(codes, want_codes)
    assert np.array_equal(first, pd.Series(values).drop_duplicates().index.to_numpy())
    assert list(values[first]) == list(want_uniques)
    codes, first = rs.log_factorize_str(values, True)
    cat = pd.Categorical(values)
    assert np.array_equal(codes, cat.codes)
    assert list(values[first]) == list(cat.categories)
