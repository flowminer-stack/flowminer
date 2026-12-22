"""Golden outputs for differential checks.
usage: golden.py <log> <outdir> [--steps a,b]
Writes <outdir>/<log>.pkl : {step: canonical result}. Compare with golden_cmp.py.
"""
import sys, os, pickle, time, warnings, logging, hashlib, resource, traceback
warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
BACK = os.environ.get("GOLD_BACK", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
sys.path.insert(0, BACK); os.chdir(BACK)
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import flowminer_accel; print("ext:", flowminer_accel.__file__, "app:", BACK, flush=True)
import numpy as np, pandas as pd
CACHE = os.environ.get("BENCH_CACHE", "/tmp/flowminer-bench-cache")
from app.services.pm.objects import PetriNet, Marking, ProcessTree, to_string

def canon(o, depth=0):
    if isinstance(o, (str, int, bool, type(None))): return o
    if isinstance(o, float): return ("f", repr(o))
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (np.floating,)): return ("f", repr(float(o)))
    if isinstance(o, np.bool_): return bool(o)
    if isinstance(o, np.ndarray):
        return ("nd", str(o.dtype), o.shape, hashlib.sha1(np.ascontiguousarray(o).tobytes() if o.dtype != object else repr(o.tolist()).encode()).hexdigest())
    if isinstance(o, Marking): return ("marking", sorted((str(p.name), int(n)) for p, n in o.items() if n))
    if isinstance(o, PetriNet):
        return ("net", sorted(str(p.name) for p in o.places), sorted((str(t.name), t.label) for t in o.transitions),
                sorted((str(a.source.name), str(a.target.name), a.weight) for a in o.arcs))
    if isinstance(o, PetriNet.Transition): return ("T", str(o.name), o.label)
    if isinstance(o, PetriNet.Place): return ("P", str(o.name))
    if isinstance(o, ProcessTree): return ("tree", to_string(o))
    if isinstance(o, pd.DataFrame):
        return ("df", list(map(str, o.columns)), [canon(o[c].to_numpy()) for c in o.columns], canon(o.index.to_numpy()))
    if isinstance(o, pd.Series): return ("series", canon(o.to_numpy()), canon(o.index.to_numpy()))
    if isinstance(o, dict):
        # keep key ORDER (dict order is part of the output)
        return ("dict", [(canon(k), canon(v)) for k, v in o.items()])
    if isinstance(o, (list, tuple)):
        if len(o) > 20000:  # big lists: hash, keep length
            h = hashlib.sha1()
            for x in o: h.update(repr(canon(x)).encode())
            return ("biglist", len(o), h.hexdigest())
        return (type(o).__name__, [canon(x) for x in o])
    if isinstance(o, (set, frozenset)): return ("set", sorted((canon(x) for x in o), key=repr))
    if hasattr(o, "__dataclass_fields__"): return ("dc", type(o).__name__, [(k, canon(getattr(o, k))) for k in o.__dataclass_fields__])
    if hasattr(o, "isoformat"): return ("t", o.isoformat())
    return ("repr", repr(o))

def load(name):
    if name == "bpic2019x6":
        base = pd.read_parquet(f"{CACHE}/bpic2019.parquet"); parts = []
        for i in range(6):
            p = base.copy(); p["case:concept:name"] = p["case:concept:name"] + f"#{i}"; parts.append(p)
        return pd.concat(parts, ignore_index=True)
    if name == "sepsis-shuffled":
        df = pd.read_parquet(f"{CACHE}/sepsis.parquet")
        return df.sample(frac=1.0, random_state=7).reset_index(drop=True)
    if name == "bpic2019-bytime":
        df = pd.read_parquet(f"{CACHE}/bpic2019.parquet").iloc[:300000]
        return df.sort_values("time:timestamp", kind="mergesort").reset_index(drop=True)
    if name == "sepsis-dirty":
        df = pd.read_parquet(f"{CACHE}/sepsis.parquet").sample(frac=1.0, random_state=3).reset_index(drop=True)
        df.loc[df.index[::97], "concept:name"] = None
        df.loc[df.index[5::131], "time:timestamp"] = pd.NaT
        df.loc[df.index[11::211], "case:concept:name"] = None
        return df
    if name == "sepsis-intcase":
        df = pd.read_parquet(f"{CACHE}/sepsis.parquet")
        df["case:concept:name"] = pd.factorize(df["case:concept:name"])[0] * 7 % 1000
        return df.sort_values("time:timestamp", kind="mergesort").reset_index(drop=True)
    if name == "sepsis-cat":
        df = pd.read_parquet(f"{CACHE}/sepsis.parquet")
        df["case:concept:name"] = df["case:concept:name"].astype("category")
        df["concept:name"] = df["concept:name"].astype("string")
        return df
    if name == "unicode":
        rng = np.random.default_rng(5)
        acts = ["Prüfen", "承認", "a", "A", "é", "e\u0301", "𝔘nicode", "z", "Zahlung €", "b b", ""]
        n = 20000
        case = rng.integers(0, 1500, n)
        df = pd.DataFrame({"case:concept:name": ["fälle-" + str(c) if c % 3 else "ケース" + str(c) for c in case],
                           "concept:name": [acts[i] for i in rng.integers(0, len(acts), n)],
                           "time:timestamp": pd.to_datetime(rng.integers(0, 10**6, n), unit="s", utc=True)})
        return df
    if name.startswith("rand"):
        seed = int(name[4:]); rng = np.random.default_rng(seed)
        n_cases = int(rng.integers(1, 400)); n_acts = int(rng.integers(1, 12))
        rows = []
        for c in range(n_cases):
            L = int(rng.integers(1, 15)); t = int(rng.integers(0, 1000))
            for _ in range(L):
                t += int(rng.integers(0, 3))  # ties happen
                rows.append((f"c{c:04d}" if seed % 2 else f"c{c}", f"act{int(rng.integers(0, n_acts))}", t))
        df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "time:timestamp"])
        df["time:timestamp"] = pd.to_datetime(df["time:timestamp"], unit="s", utc=True)
        if seed % 3 == 0: df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
        return df
    return pd.read_parquet(f"{CACHE}/{name}.parquet")

def steps_for(name, df):
    from app.services.discovery import DiscoveryService
    from app.services.conformance import ConformanceService
    from app.services.pm import discovery as pd_, conformance as pc
    from app.services import rust_accel as ra
    from app.services.mining.process_tree import process_tree_result, pnml_result
    big = len(df) > 3_000_000
    mid = len(df) > 400_000
    S = {}
    for alg, par in [("dfg", None), ("alpha", None), ("heuristic", None), ("inductive", None), ("inductive", {"threshold": 0.2}), ("split_miner", None)]:
        S[f"svc.discover.{alg}.{par}"] = lambda alg=alg, par=par: DiscoveryService().discover(df, alg, par)
    S["svc.process_tree"] = lambda: process_tree_result(df, 0.2)
    S["svc.pnml"] = lambda: pnml_result(df, 0.2)
    S["svc.conf.token_replay"] = lambda: ConformanceService().check_conformance(df, method="token_replay")
    S["svc.conf.footprints"] = lambda: ConformanceService().check_conformance(df, method="footprints")
    S["svc.variant_counter"] = lambda: sorted(ConformanceService._build_log_variant_counter(df)[0].items())
    S["pm.tree.im"] = lambda: pd_.discover_process_tree_inductive(df)
    S["pm.tree.imf02"] = lambda: pd_.discover_process_tree_inductive(df, 0.2)
    S["pm.tree.imf05"] = lambda: pd_.discover_process_tree_inductive(df, 0.5)
    S["pm.net.im"] = lambda: pd_.discover_petri_net_inductive(df)
    S["pm.net.alpha"] = lambda: pd_.discover_petri_net_alpha(df)
    S["pm.net.heu"] = lambda: pd_.discover_petri_net_heuristics(df)
    S["pm.start"] = lambda: pd_.get_start_activities(df)
    S["pm.end"] = lambda: pd_.get_end_activities(df)
    S["pm.encode_log"] = lambda: pc.encode_log(df)
    def imf_net():
        return pd_.discover_petri_net_inductive(df, 0.2)
    S["pm.tbr.imf"] = lambda: pc.token_based_replay(df, *imf_net())
    S["pm.fitness.imf"] = lambda: pc.fitness_token_based_replay(df, *imf_net())
    S["pm.precision.imf"] = lambda: pc.precision_token_based_replay(df, *imf_net())
    S["pm.gen.imf"] = lambda: pc.generalization_tbr(df, *imf_net())
    S["pm.precision.alpha"] = lambda: pc.precision_token_based_replay(df, *pd_.discover_petri_net_alpha(df))
    S["pm.tbr.heu"] = lambda: pc.token_based_replay(df, *pd_.discover_petri_net_heuristics(df))
    S["pm.precision.heu"] = lambda: pc.precision_token_based_replay(df, *pd_.discover_petri_net_heuristics(df))
    S["pm.gen.heu"] = lambda: pc.generalization_tbr(df, *pd_.discover_petri_net_heuristics(df))
    S["pm.fp.tree"] = lambda: pc.footprints_from_tree(pd_.discover_process_tree_inductive(df, 0.2))
    S["pm.fpconf.tree"] = lambda: pc.footprints_conformance_tree(df, pd_.discover_process_tree_inductive(df, 0.2))
    def fpnet():
        try: return pc.footprints_from_net(*imf_net())
        except ValueError as e: return ("ValueError", str(e))
    S["pm.fp.net"] = fpnet
    def fpconf():
        try: return pc.footprints_conformance(df, *imf_net())
        except ValueError as e: return ("ValueError", str(e))
    S["pm.fpconf.net"] = fpconf
    S["pm.playout"] = lambda: pc.playout(*imf_net(), no_traces=300, max_trace_length=100, seed=11)
    if not mid:
        S["pm.fp.log"] = lambda: pc.footprints_from_log(df)
    # alignments: deterministic only when nothing hits a time limit; give lots of time, modest state cap
    def align(sample, max_states):
        d = df
        if sample:
            keep = set(sorted(df["case:concept:name"].dropna().astype(str).unique())[:sample])
            d = df[df["case:concept:name"].astype(str).isin(keep)]
        res = pc.conformance_diagnostics_alignments(d, *pd_.discover_petri_net_inductive(d, 0.2), max_align_time_trace=3600, max_align_time=3600, max_states=max_states)
        # cost / fitness / bwc must be identical; the alignment itself too unless ties (reported separately)
        return {"cost": [None if a is None else (a["cost"], a["fitness"], a["bwc"], a["case_id"]) for a in res],
                "full": res}
    if not big:
        S["pm.align.sample"] = lambda: align(300 if len(df) > 100_000 else 0, 1500 if len(df) > 100_000 else 4000)
    if name in ("running-example", "sepsis"):
        S["svc.conf.alignment"] = lambda: ConformanceService().check_conformance(df, method="alignment", align_time_s=3600)
    for fn in ["discover_dfg", "discover_performance_dfg", "analyze_variants", "compute_edge_durations", "compute_efg",
               "compute_activity_durations", "compute_temporal_profile", "compute_rework", "compute_case_overlap",
               "compute_log_statistics", "compute_prefix_features", "discover_inductive_tree"]:
        S[f"ra.{fn}"] = lambda fn=fn: getattr(ra, fn)(df)
    S["ra.compute_edge_stats"] = lambda: ra.compute_edge_stats(df, *[str(x) for x in df["concept:name"].dropna().astype(str).value_counts().index[:2]]) if df["concept:name"].nunique() >= 2 else None
    if "resource" in df.columns or "org:resource" in df.columns:
        d2 = df.rename(columns={"resource": "org:resource"})
        for nt in ("handover", "working_together"):
            S[f"ra.sna.{nt}"] = lambda nt=nt: ra.compute_sna(d2, nt)
        S["ra.handover_network"] = lambda: ra.compute_handover_network(d2)
        S["ra.batches"] = lambda: ra.compute_batches(d2)
    # misc track
    from app.services.pm import log as pl, advanced as pa
    S["log.case_overlap"] = lambda: pl.get_case_overlap(df)
    S["log.format"] = lambda: pl.format_dataframe(df)
    S["adv.corr"] = lambda: pa.discover_correlation_dfg(df)
    if not big:
        S["adv.ilp"] = lambda: pa.discover_petri_net_ilp(df)
        S["adv.features"] = lambda: pa.extract_features_dataframe(df)
        S["adv.profiles"] = lambda: pa.trace_profiles(df)
    from app.services.mining import advanced_discovery as ad
    S["svc.adv.cluster"] = lambda: ad.cluster_log(df, 3)
    S["svc.adv.features"] = lambda: ad.get_features(df)
    S["svc.adv.corr"] = lambda: ad.run_correlation_mining(df)
    S["svc.adv.ilp"] = lambda: ad.run_discovery_ilp(df)
    def xes_rt():
        import tempfile, hashlib
        d = df if len(df) <= 400_000 else df.iloc[:400_000]
        with tempfile.TemporaryDirectory() as td:
            pl.write_xes(d, td + "/x.xes")
            raw = open(td + "/x.xes", "rb").read()
            back = pl.read_xes(td + "/x.xes")
        return (len(raw), hashlib.sha1(raw).hexdigest(), back)
    S["log.xes_roundtrip"] = xes_rt
    if "resource" in df.columns or "org:resource" in df.columns:
        d3 = df.rename(columns={"resource": "org:resource"})
        for nt in ("handover", "working_together", "subcontracting"):
            S[f"log.sna.{nt}"] = lambda nt=nt: pl.discover_sna(d3, nt)
        S["log.roles"] = lambda: pl.discover_organizational_roles(d3)
        from app.services.mining.org_mining import get_sna, get_org_roles
        S["svc.org.handover"] = lambda: get_sna(d3, "handover")
        S["svc.org.wt"] = lambda: get_sna(d3, "working_together")
        S["svc.org.roles"] = lambda: get_org_roles(d3)
    return S

def main():
    name, outdir = sys.argv[1], sys.argv[2]
    only = None
    if "--steps" in sys.argv: only = sys.argv[sys.argv.index("--steps") + 1].split(",")
    os.makedirs(outdir, exist_ok=True)
    df = load(name)
    out = {}
    path = f"{outdir}/{name}.pkl"
    if only and os.path.exists(path): out = pickle.load(open(path, "rb"))
    for step, fn in steps_for(name, df).items():
        if only and not any(step.startswith(o) for o in only): continue
        t = time.perf_counter()
        try:
            res = canon(fn())
        except BaseException as e:
            if isinstance(e, (KeyboardInterrupt, SystemExit, MemoryError)): raise
            res = ("EXC", type(e).__name__, str(e)[:300])
        dt = time.perf_counter() - t
        out[step] = res
        tag = "EXC " + res[1] + ": " + res[2][:80] if isinstance(res, tuple) and res and res[0] == "EXC" else ""
        print(f"{name:18} {step:42} {dt:8.2f}s rss {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:6.0f}MB {tag}", flush=True)
    pickle.dump(out, open(path, "wb"))

main()
