"""usage: golden_ocel.py <outdir> <label>=<path> ...   (GOLD_BACK / GOLD_EXT select the build)"""
import sys, os, pickle, time, warnings, logging, hashlib, resource, tempfile
warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
BACK = os.environ.get("GOLD_BACK", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
sys.path.insert(0, BACK); os.chdir(BACK)
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import numpy as np, pandas as pd
G=os.path.dirname(os.path.abspath(__file__))
src=open(G+"/golden.py").read()
exec(src[src.index("def canon("):src.index("def load(")])
from app.services import ocel_store
from app.services.pm.objects import PetriNet, Marking, ProcessTree, to_string
from app.services.pm import ocel as api
def frame(df):
    if df is None: return None
    h=hashlib.sha1(); cols=[]
    for c in df.columns:
        v=df[c]; cols.append((str(c), str(v.dtype)))
        if str(v.dtype).startswith("datetime"): h.update(v.astype("int64").to_numpy().tobytes())
        elif v.dtype==object: h.update(repr(v.tolist()).encode())
        else: h.update(repr(v.tolist()).encode())
    return (len(df), cols, h.hexdigest())
out_dir=sys.argv[1]; os.makedirs(out_dir, exist_ok=True)
rss=lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
for spec in sys.argv[2:]:
    label, path = spec.split("=",1); res={}
    def step(name, fn):
        t=time.perf_counter()
        try: res[name]=canon(fn())
        except BaseException as e:
            if isinstance(e,(KeyboardInterrupt,MemoryError)): raise
            res[name]=("EXC", type(e).__name__, str(e)[:200])
        tag = "EXC "+str(res[name][1:])[:90] if isinstance(res[name], tuple) and res[name][:1]==("EXC",) else ""
        print(f"{label:22} {name:18} {time.perf_counter()-t:8.2f}s rss {rss():6.0f}MB {tag}", flush=True)
    t=time.perf_counter()
    try: ocel=ocel_store._read_ocel(path)
    except ValueError as e:
        print("store refused:", str(e)[:100]); ocel=api.read_ocel(path)
    print(f"{label:22} {'read':18} {time.perf_counter()-t:8.2f}s rss {rss():6.0f}MB  ev {len(ocel.events)} ob {len(ocel.objects)} rel {len(ocel.relations)}", flush=True)
    for nm in ("events","objects","relations","o2o","e2e","object_changes"):
        res["frame."+nm]=frame(getattr(ocel,nm))
    res["globals"]=canon(ocel.globals)
    big = len(ocel.events) > 500_000
    step("summary", lambda: frame(api.ocel_objects_summary(ocel).assign(**{c: (lambda s: s.map(lambda x: tuple(x) if isinstance(x,(list,set,np.ndarray)) else x)) for c in []})) if False else (lambda s: (len(s), list(map(str,s.columns)), hashlib.sha1(repr([[sorted(map(str,x)) if isinstance(x,(set,frozenset)) else (list(x) if isinstance(x,(list,tuple,np.ndarray)) else x) for x in s[c].tolist()] for c in s.columns]).encode()).hexdigest()))(api.ocel_objects_summary(ocel)))
    step("ocdfg", lambda: api.discover_ocdfg(ocel))
    for g in ["object_interaction","object_descendants","object_inheritance","object_cobirth","object_codeath"]:
        step("graph."+g, lambda g=g: (lambda e: (len(e), hashlib.sha1(repr(sorted(map(repr,e))).encode()).hexdigest()))(api.discover_objects_graph(ocel, graph_type=g)))
    step("type_activities", lambda: {str(k): sorted(map(str,v)) for k,v in api.ocel_object_type_activities(ocel).items()})
    types=list(api.ocel_get_object_types(ocel))
    step("flatten", lambda: {str(t): frame(api.ocel_flattening(ocel,t)) for t in types[:4]})
    step("features", lambda: {str(t): frame(api.extract_ocel_features(ocel,t,limit=100)) for t in types[:3]})
    if not big:
        step("ocpn", lambda: {str(t): [len(n[0].places),len(n[0].transitions),len(n[0].arcs)] for t,n in api.discover_oc_petri_net(ocel)["petri_nets"].items()})
    def write():
        with tempfile.TemporaryDirectory() as td:
            api.write_ocel2_json(ocel, td+"/o.json")
            h=hashlib.sha1()
            with open(td+"/o.json","rb") as f:
                for ch in iter(lambda: f.read(1<<22), b""): h.update(ch)
            return (os.path.getsize(td+"/o.json"), h.hexdigest())
    step("write", write)
    pickle.dump(res, open(f"{out_dir}/ocel-{label}.pkl","wb"))
