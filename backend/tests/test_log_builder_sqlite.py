"""SQLite databases in the event log builder: list the tables, pick some,
join them on their keys and build a log."""

import sqlite3

import pandas as pd
import pytest
from httpx import AsyncClient

from app.services.infra.sqlite_tables import copy_table, list_tables
from tests.conftest import auth_header


@pytest.fixture
def shop(tmp_path):
    path = tmp_path / "shop.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers,
                             "created at" TEXT, shipped TEXT, photo BLOB, note);
        CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE empty_one (a TEXT);
        CREATE VIEW forever AS WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT i FROM n;
        CREATE TABLE odd (a INTEGER);
        INSERT INTO customers VALUES (1, 'Ana'), (2, 'Bo');
        INSERT INTO orders VALUES
            (10, 1, '2024-01-01 08:00', '2024-01-02 09:00', x'00ff', 5),
            (11, NULL, '2024-01-03 08:00', NULL, x'01', 'five'),
            (12, 2, '2024-01-04 08:00', '2024-01-05 09:00', NULL, NULL);
        INSERT INTO odd (a) VALUES (1);
        ALTER TABLE odd ADD COLUMN big TEXT GENERATED ALWAYS AS (hex(zeroblob(1000000000)));
    """)
    con.commit()
    con.close()
    return str(path)


def test_lists_ordinary_tables_with_their_links(shop):
    tables = {t["name"]: t for t in list_tables(shop)}
    assert set(tables) == {"orders", "customers", "empty_one", "odd"}
    assert tables["orders"]["row_count"] == 3
    assert tables["orders"]["foreign_keys"] == [
        {"column": "customer_id", "ref_table": "customers", "ref_column": "id"}
    ]
    assert [c["name"] for c in tables["odd"]["columns"]] == ["a"]


def test_copies_a_table_whatever_its_rows_hold(shop, tmp_path):
    out = str(tmp_path / "t.parquet")
    assert copy_table(shop, "orders", out) == ["photo"]
    df = pd.read_parquet(out)
    assert df["id"].tolist() == [10, 11, 12]
    assert df["note"].tolist() == ["5", "five", None]
    copy_table(shop, "empty_one", out)
    assert len(pd.read_parquet(out)) == 0


@pytest.mark.parametrize("table", ["forever", "sqlite_master", 'orders" --', "nope"])
def test_refuses_anything_but_a_listed_table(shop, tmp_path, table):
    with pytest.raises(ValueError, match="no table"):
        copy_table(shop, table, str(tmp_path / "t.parquet"))


@pytest.mark.asyncio
@pytest.mark.parametrize("ocel", [False, True])
async def test_build_from_two_tables(client: AsyncClient, make_user, shop, tmp_path, monkeypatch, ocel):
    from app.config import settings

    auth_headers = auth_header((await make_user())[1])
    project = (await client.post("/api/v1/projects", json={"name": "Shop"}, headers=auth_headers)).json()

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "up"))
    with open(shop, "rb") as f:
        r = await client.post("/api/v1/log-builder/upload-raw", files={"file": ("shop.db", f)}, headers=auth_headers)
    assert r.status_code == 200, r.text
    database = r.json()["database"]
    refs = []
    for table in ("orders", "customers"):
        r = await client.post("/api/v1/log-builder/database-table", json={"database": database, "table": table}, headers=auth_headers)
        assert r.status_code == 200, r.text
        refs.append(r.json()["staging_path"])
    body = {
        "project_id": project["id"], "name": "Orders / shop", "staging_path": refs[0],
        "additional_sources": [refs[1]], "databases": [database],
        "joins": [{"right_source": 0, "left_on": ["customer_id"], "right_on": ["id"]}],
        "events": [{"activity_name": "Create", "timestamp_column": "created at"},
                   {"activity_name": "Ship", "timestamp_column": "shipped"}],
        **({"ocel_mode": True, "object_type_columns": ["id", "customer_id"]} if ocel else {"case_id_column": "id"}),
    }
    r = await client.post("/api/v1/log-builder/build", json=body, headers=auth_headers)
    assert r.status_code == 201, r.text
    out = r.json()
    if ocel:
        # Customer 1 stays "1" although the column has a gap.
        assert (out["event_count"], out["object_count"]) == (5, 5)
    else:
        assert (out["total_events"], out["total_cases"]) == (5, 3)
    assert not list((tmp_path / "up" / "_builder_staging").iterdir())


@pytest.mark.asyncio
async def test_a_broken_file_is_refused(client: AsyncClient, make_user, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    auth_headers = auth_header((await make_user())[1])
    r = await client.post("/api/v1/log-builder/upload-raw", files={"file": ("x.db", b"not a database" * 99)}, headers=auth_headers)
    assert r.status_code == 400
    assert "SQLite" in r.json()["detail"]


def test_ids_with_gaps_keep_their_form():
    from app.services.infra.tabular import plain_ids

    assert plain_ids(pd.Series([17.0, None])).astype("string").tolist()[0] == "17"
    assert plain_ids(pd.Series([1.5, None])).tolist()[0] == 1.5


@pytest.mark.parametrize("ocel", [False, True])
def test_event_names_from_a_column(tmp_path, ocel):
    from app.services.log_builder import build_event_log, build_ocel

    src = tmp_path / "history.csv"
    src.write_text("order,status,at\n1,new,2024-01-01\n1,paid,2024-01-02\n2,new,2024-01-03\n2,,2024-01-04\n2, ,2024-01-05\n")
    events = [{"activity_column": "status", "timestamp_column": "at"}]
    if ocel:
        out = build_ocel(str(src), ["order"], events, str(tmp_path / "o.jsonocel"))
        assert out["event_count"] == 3
    else:
        out = build_event_log(str(src), "order", events)
        assert out["total_events"] == 3
    assert out["activities"] == ["new", "paid"]


def test_an_event_needs_a_name():
    from app.services.log_builder import _check_event

    with pytest.raises(ValueError, match="activity_column"):
        _check_event({"timestamp_column": "at"}, pd.DataFrame({"at": []}))


def test_preview_of_numbers_with_gaps_and_of_epoch_times(tmp_path):
    import json

    from app.services.log_builder import preview_table

    src = tmp_path / "t.csv"
    src.write_text("id,ref,seen_epoch_ms,created_at,amount\n1,5,1672816020000,1672856700,1672856700\n2,,,1672906080,1672856701\n")
    out = preview_table(str(src))
    json.dumps(out, allow_nan=False)
    assert out["sample_rows"][1]["ref"] is None
    assert [c["kind"] for c in out["columns"]] == ["numeric", "numeric", "datetime_like", "datetime_like", "numeric"]


@pytest.mark.parametrize("values, want", [
    (["16:28", "07:05:09", None, "nope"], ["16:28:00", "07:05:09", None, None]),
    (["162800", "070509"], ["16:28:00", "07:05:09"]),
    ([162800.0, 70509.0, None], ["16:28:00", "07:05:09", None]),
    ([60120, 25509, 60180], ["16:42:00", "07:05:09", "16:43:00"]),  # seconds since midnight
    ([162800, 240000, 990000], ["16:28:00", None, None]),
])
def test_time_of_day(values, want):
    from app.services.infra.tabular import parse_clock

    got = parse_clock(pd.Series(values))
    assert [None if pd.isna(t) else str(pd.Timestamp(0) + t)[11:19] for t in got] == want


def test_dates_written_as_numbers():
    from app.services.infra.tabular import parse_times

    assert parse_times(pd.Series([20230102, 20231301, None])).astype(str).tolist() == ["2023-01-02 00:00:00+00:00", "NaT", "NaT"]
    assert str(parse_times(pd.Series([20230102162800]))[0]) == "2023-01-02 16:28:00+00:00"


def test_date_and_time_in_two_columns(tmp_path):
    from app.services.log_builder import build_event_log, preview_table

    src = tmp_path / "cdhdr.csv"
    src.write_text("doc,tcode,change_date,change_time\n1,ME21N,20230102,162800\n1,ME29N,20230103,70509\n1,MIGO,20230104,\n")
    assert [c["kind"] for c in preview_table(str(src))["columns"]] == ["numeric", "text", "datetime_like", "clock"]
    out = str(tmp_path / "log.csv")
    build_event_log(str(src), "doc", [{"activity_column": "tcode", "timestamp_column": "change_date", "time_column": "change_time"}], output_path=out)
    assert pd.read_csv(out)["timestamp"].str[:19].tolist() == ["2023-01-02 16:28:00", "2023-01-03 07:05:09", "2023-01-04 00:00:00"]


def test_a_short_column_of_seconds_goes_by_its_name():
    from app.services.infra.tabular import parse_clock

    assert parse_clock(pd.Series([60120], name="posting_seconds"))[0] == pd.Timedelta("16:42:00")


@pytest.mark.parametrize("ocel", [False, True])
def test_an_order_joined_to_its_lines_is_created_once(tmp_path, ocel):
    from app.services.log_builder import build_event_log, build_ocel

    (tmp_path / "lines.csv").write_text("line,order,picked\na,1,2024-01-02\nb,1,2024-01-02\nc,2,2024-01-05\nd,,2024-01-06\n")
    (tmp_path / "orders.csv").write_text("order,created\n1,2024-01-01\n2,2024-01-03\n")
    args = dict(
        events=[{"activity_name": "Create", "timestamp_column": "created"}, {"activity_name": "Pick", "timestamp_column": "picked"}],
        additional_sources=[str(tmp_path / "orders.csv")],
        joins=[{"right_source": 0, "left_on": ["order"], "right_on": ["order"], "how": "left"}],
    )
    lines = str(tmp_path / "lines.csv")
    if ocel:
        out = build_ocel(lines, ["order", "line"], output_path=str(tmp_path / "o.jsonocel"), **args)
        assert (out["event_count"], out["object_count"]) == (6, 6)
        rel = out["ocel"].relations
        assert sorted(rel[rel["ocel:activity"] == "Create"]["ocel:oid"]) == ["1", "2", "a", "b", "c"]
    else:
        log = str(tmp_path / "log.csv")
        build_event_log(lines, "order", output_path=log, **args)
        got = pd.read_csv(log)
        # Two lines picked at the same time stay two events.
        assert got.groupby(["case_id", "activity"]).size().to_dict() == {
            (1, "Create"): 1, (1, "Pick"): 2, (2, "Create"): 1, (2, "Pick"): 1,
        }


@pytest.mark.parametrize("ocel", [False, True])
def test_events_from_several_tables_make_one_log(tmp_path, ocel):
    from app.services.log_builder import build_event_log, build_ocel

    (tmp_path / "orders.csv").write_text("id,parent,created\n1,,2024-01-01\n2,1,2024-01-03\n")
    # The same orders under another column name, one of them as text.
    (tmp_path / "scans.csv").write_text("order_ref,scan,at\n1,packed,2024-01-02\n2,packed,2024-01-04\nX9,lost,2024-01-05\n")
    orders = dict(file_path=str(tmp_path / "orders.csv"), events=[{"activity_name": "Create", "timestamp_column": "created"}])
    scans = dict(file_path=str(tmp_path / "scans.csv"), events=[{"activity_column": "scan", "timestamp_column": "at"}])
    if ocel:
        out = build_ocel(
            **orders, object_type_columns=["id", "parent"], object_type_names={"id": "order", "parent": "order"},
            output_path=str(tmp_path / "o.jsonocel"),
            more_tables=[{**scans, "object_type_columns": ["order_ref"], "object_type_names": {"order_ref": "order"}}],
        )
        assert (out["event_count"], out["object_count"], out["object_types"]) == (5, 3, ["order"])
        rel = out["ocel"].relations
        assert rel["ocel:oid"].value_counts().to_dict() == {"1": 3, "2": 2, "X9": 1}
    else:
        log = str(tmp_path / "log.csv")
        out = build_event_log(**orders, case_id_column="id", output_path=log, more_tables=[{**scans, "case_id_column": "order_ref"}])
        assert (out["total_events"], out["total_cases"]) == (5, 3)
        got = pd.read_csv(log, dtype=str).groupby("case_id")["activity"].agg(list).to_dict()
        assert got == {"1": ["Create", "packed"], "2": ["Create", "packed"], "X9": ["lost"]}


@pytest.mark.asyncio
async def test_a_further_table_can_not_name_a_file_elsewhere(client: AsyncClient, make_user, shop, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "up"))
    headers = auth_header((await make_user())[1])
    project = (await client.post("/api/v1/projects", json={"name": "Shop"}, headers=headers)).json()
    r = await client.post("/api/v1/log-builder/upload-raw", files={"file": ("a.csv", b"id,at\n1,2024-01-01\n")}, headers=headers)
    table = {"staging_path": r.json()["staging_path"], "case_id_column": "id", "events": [{"activity_name": "A", "timestamp_column": "at"}]}
    for bad in (
        {**table, "staging_path": shop},
        {**table, "additional_sources": [shop]},
        {**table, "joins": [{"right_source": shop, "left_on": ["id"]}]},
    ):
        body = {**table, "project_id": project["id"], "name": "x", "more_tables": [bad]}
        assert (await client.post("/api/v1/log-builder/build", json=body, headers=headers)).status_code == 400
    body = {**table, "project_id": project["id"], "name": "x", "more_tables": [table]}
    r = await client.post("/api/v1/log-builder/build", json=body, headers=headers)
    assert r.status_code == 201 and r.json()["total_events"] == 2


def test_id_lists_become_a_column_per_kind():
    from app.services.infra.id_lists import LIST_SEP, unpack_id_lists

    df = pd.DataFrame({
        "refs": ['["FF-ORDER-01","FF-ITEM-07","FF-ITEM-08"]', None, '["FF-ORDER-02"]', "[]"],
        "payload": ['{"by":"x","ids":["U1"]}', '{"ids":[]}', "{}", '{"ids":["U2",null]}'],
        "plain": ["SO-1;RFQ-1", "SO-2", None, "SO-3"],
        "note": ["late, twice", "1,234", "a;b", "SO-1; see mail"],
        "tags": ['[{"a":1}]', "[true]", "[[1]]", "[]"],
        "n": [1, 2, 3, 4],
    }, index=[5, 6, 7, 8])
    out, kinds = unpack_id_lists(df)
    assert kinds == {
        "refs: ITEM": "ITEM", "refs: ORDER": "ORDER", "payload.ids: U": "U", "plain: RFQ": "RFQ", "plain: SO": "SO",
    }
    assert out["refs: ITEM"].tolist()[0] == f"FF-ITEM-07{LIST_SEP}FF-ITEM-08"
    assert out["refs: ORDER"].dropna().to_dict() == {5: "FF-ORDER-01", 7: "FF-ORDER-02"}
    assert out["payload.ids: U"].dropna().to_dict() == {5: "U1", 8: "U2"}
    assert out[df.columns.tolist()].equals(df)


def test_uuids_are_one_kind():
    import uuid

    from app.services.infra.id_lists import unpack_id_lists

    cells = [f'["{uuid.UUID(int=i * 2**121 + i)}","{uuid.UUID(int=i * 7 * 2**117)}"]' for i in range(1, 60)]
    _, kinds = unpack_id_lists(pd.DataFrame({"r": cells}))
    assert list(kinds.values()) == ["ids"]


@pytest.mark.parametrize("ocel", [False, True])
def test_build_on_an_id_list(tmp_path, ocel):
    from app.services.log_builder import build_event_log, build_ocel, preview_table

    src = tmp_path / "t.csv"
    src.write_text('key,at,refs\n1,2024-01-01,"[""O-1"",""I-1""]"\n2,2024-01-02,"[""O-1"",""O-2""]"\n3,2024-01-03,[]\n')
    assert [(c["name"], c["list_of"]) for c in preview_table(str(src))["columns"][3:]] == [("refs: I", "I"), ("refs: O", "O")]
    assert preview_table(str(src))["sample_rows"][1]["refs: O"] == "O-1, O-2"
    events = [{"activity_name": "Post", "timestamp_column": "at"}]
    if ocel:
        out = build_ocel(str(src), ["refs: O", "refs: I"], events, str(tmp_path / "o.jsonocel"), object_type_names={"refs: O": "O", "refs: I": "I"})
        assert (out["event_count"], out["object_count"], sorted(out["object_types"])) == (2, 3, ["I", "O"])
        assert sorted(out["ocel"].relations["ocel:oid"]) == ["I-1", "O-1", "O-1", "O-2"]
    else:
        log = str(tmp_path / "log.csv")
        build_event_log(str(src), "refs: O", events, output_path=log, passthrough_columns=["refs: I", "key"])
        got = pd.read_csv(log)
        assert got[["case_id", "key"]].values.tolist() == [["O-1", 1], ["O-1", 2], ["O-2", 2]]
