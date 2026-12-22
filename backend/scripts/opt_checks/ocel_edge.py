import sys, os, json, tempfile, math, random
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import flowminer_accel as rs, numpy as np, hashlib
def canon(o):
    if isinstance(o, np.ndarray): return [canon(x) for x in o.tolist()]
    if isinstance(o, float): return "nan" if math.isnan(o) else repr(o)
    if isinstance(o, dict): return {k: canon(v) for k,v in o.items()}
    if isinstance(o, (list,tuple)): return [canon(x) for x in o]
    return repr(o)
r=random.Random(1)
def rv():
    return r.choice([1, -3, 2.5, 1e30, 18446744073709551615, 9223372036854775807, True, None, "txt", "", "ü€", [1,"a"], {"b":1,"a":[2]}, 0.1, 1.0, "null"])
def rid(): return r.choice(["o1","o2","e1", 7, 3.5, None, True, "x y", "é"])
docs=[]
for k in range(400):
    evs=[]; obs=[]
    for i in range(r.randint(0,4)):
        e={"id": rid(), "type": rid(), "time": r.choice(["2020-01-01T00:00:00Z", 5, None, "t"])}
        if r.random()<0.8: e["attributes"]=r.choice([None, [dict(name=rid(), **({"value": rv()} if r.random()<0.9 else {})) for _ in range(r.randint(0,3))]])
        if r.random()<0.8: e["relationships"]=r.choice([None,[dict(objectId=rid(), **({"qualifier": r.choice(["q",None,3,""])} if r.random()<0.7 else {})) for _ in range(r.randint(0,3))]])
        if r.random()<0.2: e["extra"]={"x":[1,2]}
        if r.random()<0.05: del e["time"]
        evs.append(e)
    for i in range(r.randint(0,4)):
        o={"id": rid(), "type": rid()}
        if r.random()<0.8: o["attributes"]=[dict(name=rid(), value=rv(), **({"time": r.choice(["2021-01-01T00:00:00Z", None, "x", 4])} if r.random()<0.7 else {})) for _ in range(r.randint(0,3))]
        if r.random()<0.6: o["relationships"]=[dict(objectId=rid(), qualifier=r.choice(["q",None])) for _ in range(r.randint(0,2))]
        obs.append(o)
    d={}
    if r.random()<0.9: d["events"]=evs
    if r.random()<0.9: d["objects"]=obs
    if r.random()<0.1: d["events"]=None
    d["objectTypes"]=[{"name":"a","attributes":[{"name":"n","type":"string"},{"name":3,"type":None}]}]
    d["eventTypes"]=[{"name":"b","attributes":[]}]
    docs.append(json.dumps(d))
docs.append('{"events": [{"id":"a","type":"t","time":"x","id":"b"}], "objects": []}')
docs.append('{"events": [], "objects": [], "events": []}')
docs.append('{"events": [{"id":"a","type":"t","time":"x"}')
h=hashlib.sha1(); errs=0
with tempfile.TemporaryDirectory() as td:
    for i,doc in enumerate(docs):
        p=td+"/d.json"; open(p,"w").write(doc)
        try:
            rr=rs.ocel_parse_json(p); [rr.pop(k, None) for k in ("ev_keep","ob_keep","rel_ob","rel_rows","ev_time_ns")]; res=repr(canon(rr))
        except Exception as e: res="ERR:"+type(e).__name__; errs+=1
        h.update(res.encode())
        if os.environ.get("STRETCHES"):
            for st in (1, 7, 64):
                try:
                    rr=rs.ocel_parse_json(p, st); [rr.pop(k, None) for k in ("ev_keep","ob_keep","rel_ob","rel_rows","ev_time_ns")]; r2=repr(canon(rr))
                except Exception as e: r2="ERR:"+type(e).__name__
                if r2!=res: print("STRETCH DIFF", i, st)
        if os.environ.get("DUMP"): print(i, res[:200])
print(h.hexdigest(), "errors", errs, "of", len(docs))
