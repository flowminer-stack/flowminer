"""XES attributes that hold other attributes (the CoSeLoG logs of Dutch
municipalities) must come in as plain columns: analyses group by them."""

import json

from app.services.pm.log import read_xes

XES = b"""<log><trace><string key="concept:name" value="c"/>
<event><string key="concept:name" value="a"/><date key="time:timestamp" value="2026-01-01T00:00:00Z"/>
<string key="question" value="Yes"><string key="code" value="Q1"/><int key="n" value="3"/></string>
<list key="docs"><string key="d" value="x"/></list></event>
<event><string key="concept:name" value="b"/><date key="time:timestamp" value="2026-01-02T00:00:00Z"/>
<string key="question" value="No"/></event>
</trace></log>"""


def test_nested_attributes_become_columns():
    df = read_xes(XES)
    assert list(df["question"]) == ["Yes", "No"]
    assert df["question:code"][0] == "Q1" and df["question:n"][0] == 3 and df["question:code"].isna()[1]
    assert "x" in df["docs"][0] and json.loads(df["docs"][0])
    for c in df:
        df[c].nunique()  # raises on a dict
