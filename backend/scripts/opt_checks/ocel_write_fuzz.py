"""Bytes written by write_ocel2_json for generated OCELs: ocel_write_fuzz.py <out.pkl> (GOLD_BACK / GOLD_EXT pick the build)."""
import sys, os, hashlib, tempfile, pickle, warnings; warnings.filterwarnings("ignore")
BACK=os.environ.get("GOLD_BACK", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
sys.path.insert(0, BACK); os.chdir(BACK)
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import numpy as np, pandas as pd
from app.services.pm import ocel as api
from app.services.pm.ocel import EID, OID, OTYPE, ACT, TS, QUAL, OID_2, FIELD
ODD = ["plain", "q\"uote", "back\\slash", "tab\tnew\nline\r", "ctl\x01\x1f\x7f", "é latin", "ÿ\xa0", "€ bmp 中文", "𝔘 astral 😀", "", " ", "</tag>", "\x00nul", "\x08\x0c"]
class S(str): pass
def make(seed):
    r = np.random.default_rng(seed)
    n_ob = int(r.integers(1, 40)) if seed % 5 else int(r.integers(2500, 5000))
    n_ev = int(r.integers(0, 60)) if seed % 7 else int(r.integers(2500, 6000))
    odd = lambda k: [ODD[int(i)] + str(j) for j, i in enumerate(r.integers(0, len(ODD), k))]
    ob_ids = odd(n_ob) if seed % 3 else [str(i) for i in range(n_ob)]
    if seed % 11 == 4: ob_ids = list(range(n_ob))          # numbers as ids
    objects = pd.DataFrame({OID: pd.Series(ob_ids, dtype=object), OTYPE: [["A", "B\"", "C é"][i % 3] for i in range(n_ob)]})
    if seed % 2: objects["size"] = r.normal(size=n_ob); objects.loc[objects.index[::3], "size"] = np.nan
    if seed % 4 == 1: objects["label"] = [None if i % 5 == 0 else ODD[i % len(ODD)] for i in range(n_ob)]
    if seed % 6 == 2: objects["n"] = r.integers(0, 5, n_ob)
    ev_ids = [f"e{i}" for i in range(n_ev)] if seed % 4 else odd(n_ev)
    events = pd.DataFrame({EID: pd.Series(ev_ids, dtype=object),
                           TS: pd.to_datetime(np.sort(r.integers(0, 10**9, n_ev)) * 10**9 + (123456789 if seed % 3 == 0 else 0), utc=True),
                           ACT: pd.Series([["create", "pay \"now\"", "ship\n"][i % 3] for i in range(n_ev)], dtype=object)})
    if seed % 2 == 0: events["cost"] = r.integers(0, 100, n_ev)
    if seed % 3 == 1: events["note"] = [[None, "x", "tab\t", 1.5, True, 7, float("inf"), np.float32(2.5), np.int64(3), "é", "😀", S("sub")][i % 12] for i in range(n_ev)]
    if seed % 5 == 3: events["flag"] = pd.array([None if i % 4 == 0 else bool(i % 2) for i in range(n_ev)], dtype="boolean")
    if seed % 6 == 0: events["when"] = pd.to_datetime(np.arange(n_ev) * 10**9 + 5, utc=True)
    n_rel = int(n_ev * r.integers(0, 4)) if n_ev else 0
    re = r.integers(0, max(n_ev, 1), n_rel); ro = r.integers(0, n_ob + (2 if seed % 9 == 0 else 0), n_rel)
    all_ob = ob_ids + ["ghost1", "ghost2"]
    rel = pd.DataFrame({EID: pd.Series([ev_ids[i] for i in re], dtype=object), ACT: [events[ACT].iloc[i] for i in re], TS: events[TS].array[re] if n_rel else pd.to_datetime([], utc=True),
                        OID: pd.Series([all_ob[i] for i in ro], dtype=object), OTYPE: "A",
                        QUAL: pd.Series([[None, "q", "é\"", ""][i % 4] if seed % 2 else "uses" for i in range(n_rel)], dtype=object)})
    n_oo = int(r.integers(0, 3 * n_ob)) if seed % 3 != 2 else 0
    o2o = pd.DataFrame({OID: pd.Series([ob_ids[i] for i in r.integers(0, n_ob, n_oo)], dtype=object),
                        OID_2: pd.Series([ob_ids[i] for i in r.integers(0, n_ob, n_oo)], dtype=object),
                        QUAL: pd.Series([["part of", None, "ünï"][i % 3] for i in range(n_oo)], dtype=object)}) if n_oo or seed % 2 else None
    changes = None
    if seed % 4 == 1:
        k = int(r.integers(1, 30)); idx = r.integers(0, n_ob, k)
        changes = pd.DataFrame({OID: pd.Series([ob_ids[i] for i in idx], dtype=object), OTYPE: [objects[OTYPE].iloc[i] for i in idx],
                                TS: pd.to_datetime(r.integers(1, 10**6, k) * 10**9, utc=True), FIELD: "label",
                                "label": [ODD[i % len(ODD)] for i in range(k)]})
    if seed % 13 == 6 and n_ev: events.loc[events.index[-1], ACT] = "lone \ud800 surrogate"
    return api.OCEL(events=events, objects=objects, relations=rel, o2o=o2o, object_changes=changes)
res = []
with tempfile.TemporaryDirectory() as td:
    for seed in range(int(sys.argv[2]) if len(sys.argv) > 2 else 140):
        try:
            o = make(seed)
            api.write_ocel2_json(o, td + "/o.json")
            raw = open(td + "/o.json", "rb").read()
            res.append((len(raw), hashlib.sha1(raw).hexdigest()))
        except Exception as e:
            res.append(("ERR", type(e).__name__, str(e)[:160]))
pickle.dump(res, open(sys.argv[1], "wb"))
print(len(res), "logs,", sum(1 for x in res if x[0] == "ERR"), "errors,", sum(x[0] for x in res if x[0] != "ERR") // 1000, "kB")
