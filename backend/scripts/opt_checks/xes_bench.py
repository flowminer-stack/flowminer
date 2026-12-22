import sys, os, time, warnings, resource, hashlib; warnings.filterwarnings("ignore")
BACK=os.environ.get("GOLD_BACK", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
sys.path.insert(0, BACK); os.chdir(BACK)
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import pandas as pd, numpy as np, flowminer_accel as rs
from app.services.pm import log as L
path=sys.argv[1]; mode=sys.argv[2] if len(sys.argv)>2 else "read"
rss=lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
def dfhash(df):
    h=hashlib.sha1()
    for c in df.columns:
        v=df[c]
        h.update(str(c).encode()); h.update(str(v.dtype).encode())
        if v.dtype==object: h.update(repr(v.tolist()).encode())
        else: h.update(np.ascontiguousarray(v.to_numpy()).tobytes() if not str(v.dtype).startswith("datetime") else v.astype("int64").to_numpy().tobytes())
    return h.hexdigest()[:16]
t=time.perf_counter(); df=L.read_xes(path); dt=time.perf_counter()-t
print(f"read {os.path.basename(path)}: {dt:.2f}s peak {rss():.0f}MB rows {len(df)} cols {len(df.columns)}", flush=True)
if "hash" in mode: print("  frame hash", dfhash(df), flush=True)
if "write" in mode:
    out=sys.argv[3]
    f=L.format_dataframe(df); r0=rss()
    t=time.perf_counter(); L.write_xes(f, out); dt=time.perf_counter()-t
    h=hashlib.sha1()
    with open(out,"rb") as fh:
        for chunk in iter(lambda: fh.read(1<<22), b""): h.update(chunk)
    print(f"write: {dt:.2f}s peak {rss():.0f}MB (before write {r0:.0f}MB) size {os.path.getsize(out)/1e6:.0f}MB sha {h.hexdigest()[:16]}", flush=True)
