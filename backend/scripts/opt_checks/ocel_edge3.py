"""Frames of generated OCEL JSON documents: ocel_edge3.py <out.pkl> (GOLD_BACK / GOLD_EXT pick the build)."""
import sys, os, json, tempfile, random, pickle, warnings; warnings.filterwarnings("ignore")
S=os.path.dirname(os.path.abspath(__file__))
BACK=os.environ.get("GOLD_BACK", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
sys.path.insert(0, BACK); os.chdir(BACK)
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
src=open(S+"/ocel_edge.py").read()
src=src[src.index("r=random.Random(1)"):src.index("h=hashlib.sha1()")]
exec(src)   # docs: the 403 odd documents
r2=random.Random(7)
for k in range(300):
    n_ob=r2.randint(1,6); n_ev=r2.randint(0,12)
    sorted_times=r2.random()<0.5; t=0; evs=[]
    for i in range(n_ev):
        t = t + r2.randint(0,2) if sorted_times else r2.randint(0,20)
        e={"id": f"e{i if r2.random()<0.9 else r2.randint(0,n_ev)}", "type": r2.choice("abc"),
           "time": f"2024-03-{1+t//24:02d}T{t%24:02d}:00:00" + r2.choice(["Z","Z","Z",".5Z","+00:00"] if k%3 else ["Z"])}
        if r2.random()<0.7: e["attributes"]=[{"name": r2.choice(["x","y","z"]), "value": r2.choice([1,"v",2.5,None,"null","true"])} for _ in range(r2.randint(0,3))]
        if r2.random()<(0.95 if k%2 else 0.6):
            e["relationships"]=[{"objectId": f"o{r2.randint(0,n_ob+(0 if k%4 else 1))}", "qualifier": r2.choice(["q","p",None])} for _ in range(r2.randint(1,3))]
        evs.append(e)
    obs=[{"id": f"o{i if r2.random()<0.9 else 0}", "type": r2.choice(["A","B"]),
          "attributes":[{"name": r2.choice(["w","x"]), "value": r2.choice([1,"s"]), "time": r2.choice(["1970-01-01T00:00:00Z","2024-03-02T00:00:00Z"])} for _ in range(r2.randint(0,3))],
          "relationships":[{"objectId": f"o{r2.randint(0,n_ob)}", "qualifier": "rel"} for _ in range(r2.randint(0,2))]} for i in range(n_ob)]
    d={"objectTypes":[{"name":"A","attributes":[{"name":"w","type":"string"},{"name":"x","type":r2.choice(["string","integer","float"])}]}],
       "eventTypes":[{"name":"a","attributes":[{"name":"x","type":r2.choice(["string","integer","boolean"])},{"name":"y","type":"time"}]}],
       "events": evs, "objects": obs}
    if k%5==0: d={"objects": obs, "events": evs, **{x:d[x] for x in ("objectTypes","eventTypes")}}
    docs.append(json.dumps(d, indent=(None if k%2 else 1)))
from app.services.pm import ocel as api
def frame(df):
    if df is None: return None
    return (len(df), [(str(c), str(df[c].dtype), repr(df[c].astype("int64").tolist() if str(df[c].dtype).startswith("datetime") else df[c].tolist())) for c in df.columns], repr(list(df.index)), type(df.index).__name__)
res=[]
with tempfile.TemporaryDirectory() as td:
    for i,doc in enumerate(docs):
        p=td+"/d.json"; open(p,"w").write(doc)
        try:
            o=api.read_ocel_json(p); res.append([frame(getattr(o,n)) for n in ("events","objects","relations","o2o","e2e","object_changes")]+[repr(o.globals)])
        except Exception as e: res.append(("ERR", type(e).__name__, str(e)[:100]))
pickle.dump(res, open(sys.argv[1],"wb"))
print(len(res), "docs,", sum(1 for v in res if isinstance(v,tuple)), "errors,", sum(v[2][0] for v in res if not isinstance(v,tuple)), "relations")
