"""app.services.pm.parquet.read_parquet returns the frame pd.read_parquet does."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from app.services.pm import parquet as pp


def _same(path):
    got, want = pp.read_parquet(str(path)), pd.read_parquet(path)
    pd.testing.assert_frame_equal(got, want, check_exact=True, check_column_type=True, check_index_type=True)
    assert list(got.dtypes) == list(want.dtypes)
    assert type(got.index) is type(want.index)
    assert got.attrs == want.attrs
    for c in got.columns:
        if got[c].dtype == object:
            assert [type(v) for v in got[c]] == [type(v) for v in want[c]], c
    return got


def _frame(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "case:concept:name": [f"c{i // 7}" for i in range(n)],
            "concept:name": rng.choice(["a", "b", "ç", ""], n),
            "time:timestamp": pd.to_datetime(rng.integers(0, 10**9, n), unit="s", utc=True),
            "naive": pd.to_datetime(rng.integers(0, 10**9, n), unit="ms"),
            "i": rng.integers(-5, 5, n),
            "u8": rng.integers(0, 200, n).astype("uint8"),
            "f": rng.normal(size=n),
            "f32": rng.normal(size=n).astype("float32"),
            "b": rng.integers(0, 2, n).astype(bool),
        }
    )


@pytest.mark.parametrize("group", [1, 7, 100, 1000])
def test_plain_columns(tmp_path, group):
    df = _frame(500, group)
    p = tmp_path / "a.parquet"
    df.to_parquet(p, index=False, row_group_size=group)
    got = _same(p)
    assert len(got) == 500


def test_missing_values_in_some_row_groups(tmp_path):
    df = _frame(300, 3)
    df["s_null"] = [None if 100 <= i < 200 else "x" for i in range(300)]
    df["s_some"] = [None if i % 11 == 0 else f"v{i % 5}" for i in range(300)]
    df["i_null"] = pd.array([None if i < 100 else i for i in range(300)], dtype="Int64")
    df["i_late"] = pd.array([None if i == 250 else 2**60 + i for i in range(300)], dtype="Int64")
    df["b_null"] = pd.array([None if 100 <= i < 105 else bool(i % 2) for i in range(300)], dtype="boolean")
    df["b_group"] = pd.array([None if i >= 200 else bool(i % 2) for i in range(300)], dtype="boolean")
    df["t_null"] = df["time:timestamp"].where(df["i"] > 0)
    df["f_nan"] = df["f"].where(df["i"] > 0)
    df["all_null_f"] = np.nan
    p = tmp_path / "a.parquet"
    # Write through Arrow types so the file has plain int/bool columns with nulls.
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.Table.from_pandas(df, preserve_index=False).replace_schema_metadata(None)
    pq.write_table(table, p, row_group_size=100)
    _same(p)
    df.to_parquet(p, index=False, row_group_size=100)
    _same(p)


@pytest.mark.parametrize(
    "make",
    [
        lambda df: df.assign(cat=df["concept:name"].astype("category")),
        lambda df: df.assign(day=[dt.date(2020, 1, 1 + i % 28) for i in range(len(df))]),
        lambda df: df.assign(lst=[[i, i + 1] for i in range(len(df))]),
        lambda df: df.set_index("case:concept:name"),
        lambda df: df.set_index(pd.RangeIndex(5, 5 + len(df))),
        lambda df: df.assign(td=pd.to_timedelta(df["i"], unit="s")),
    ],
)
def test_other_files_go_to_pandas(tmp_path, make):
    df = make(_frame(200, 1))
    p = tmp_path / "a.parquet"
    df.to_parquet(p, row_group_size=50)
    _same(p)


def test_single_row_group_and_empty(tmp_path):
    p = tmp_path / "a.parquet"
    _frame(50, 2).to_parquet(p, index=False)
    _same(p)
    _frame(0, 2).to_parquet(p, index=False)
    _same(p)


def test_missing_file_raises_like_pandas(tmp_path):
    with pytest.raises(FileNotFoundError):
        pp.read_parquet(str(tmp_path / "none.parquet"))
