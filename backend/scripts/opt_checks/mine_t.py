"""Time the mining request paths on one log: mine_t.py <log> [prefix[,prefix...]] [--dump out.pkl]
GOLD_BACK / GOLD_EXT pick the build. With --dump the canonical results are pickled (golden.py's canon)."""
import sys, os, time, warnings, logging, resource, pickle
warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
BACK = os.environ.get("GOLD_BACK", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
sys.path.insert(0, BACK); os.chdir(BACK)
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import numpy as np, pandas as pd, hashlib
S = os.path.dirname(os.path.abspath(__file__))
src = open(S + "/golden.py").read()
from app.services.pm.objects import PetriNet, Marking, ProcessTree, to_string
exec(src[src.index("def canon("):src.index("def load(")])
exec(src[src.index("def load("):src.index("def steps_for(")])
CACHE = os.environ.get("BENCH_CACHE", "/tmp/flowminer-bench-cache")
name = sys.argv[1]
only = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else ""
dump = sys.argv[sys.argv.index("--dump") + 1] if "--dump" in sys.argv else None
df = load(name)
if "resource" in df.columns: df = df.rename(columns={"resource": "org:resource"})
from app.services.mining_engine import MiningEngine
E_ = MiningEngine()
acts = [str(a) for a in df["concept:name"].dropna().astype(str).value_counts().index[:3]]
a0, a1 = acts[0], acts[1 % len(acts)]
case0 = str(df["case:concept:name"].dropna().iloc[len(df) // 2])
from app.services.mining import performance as P, discovery_views as V, case_explorer as C, insights as I, formal_methods as F, simulation as Sim, org_mining as O
from app.services.statistics import StatisticsService
from app.services.variant_analysis import VariantAnalysisService
from app.services.bottleneck import BottleneckService
steps = {
    "perf.temporal_profile": lambda: P.get_temporal_profile(df),
    "perf.batches": lambda: P.get_batches(df),
    "perf.case_overlap": lambda: P.get_case_overlap(df),
    "views.edge_stats": lambda: V.get_edge_stats(df, a0, a1),
    "views.performance_dfg": lambda: V.get_performance_dfg(df),
    "views.efg": lambda: V.get_efg(df),
    "views.rework": lambda: V.get_rework(df),
    "views.spectrum": lambda: V.get_performance_spectrum(df),
    "cases.list": lambda: C.get_cases(df),
    "cases.detail": lambda: C.get_case_detail(df, case0),
    "cases.timeline": lambda: C.get_timeline(df),
    "cases.dotted": lambda: C.get_dotted_chart(df),
    "cases.activity_detail": lambda: C.get_activity_detail(E_, df, a0),
    "formal.dcr": lambda: F.discover_dcr_rules(df),
    "formal.ltl": lambda: F.check_ltl(df, f'"{a0}" BEFORE "{a1}" OR NOT "{a0}"'),
    "formal.skeleton": lambda: F.get_log_skeleton(df),
    "formal.declare": lambda: F.get_declare(df),
    "org.social": lambda: O.get_social_network(df),
    "org.staff": lambda: O.discover_staff_assignment(df),
    "org.four_eyes": lambda: O.check_four_eyes(df, a0, a1),
    "stats.compute": lambda: StatisticsService().compute_statistics(df) if hasattr(StatisticsService, "compute_statistics") else None,
    "variants.analyze": lambda: VariantAnalysisService().analyze_variants(df),
    "bottleneck.analyze": lambda: BottleneckService().analyze_bottlenecks(df),
    "sim.summary": lambda: Sim.generate_summary(E_, df),
    "insights": lambda: I.generate_insights(E_, df),
    # Round 8: the engine methods behind the remaining routes.
    "drift.detect": lambda: E_.detect_drifts(df),
    "adv.decision_rules": lambda: E_.discover_decision_rules(df),
    "adv.dbscan": lambda: E_.cluster_log_dbscan(df),
    "adv.twin": lambda: E_.digital_twin_parameters(df),
    "sim.des_params": lambda: E_.mine_des_parameters(df),
    "queue.analyze": lambda: E_.analyze_queue(df),
    # Round 9: repeatable since the playout has a fixed seed.
    "conf.stochastic": lambda: E_.compute_stochastic_conformance(df),
    "conf.jsd": lambda: E_.conformance_service.check_conformance(df, method="jsd"),
}
_TD = [{"type": "response", "activity_a": a0, "activity_b": a1, "bound_value": 2, "bound_unit": "days"},
       {"type": "precedence", "activity_a": a0, "activity_b": a1, "bound_value": 12, "bound_unit": "hours", "business_days": True},
       {"type": "existence", "activity_a": a1, "bound_value": 5, "bound_unit": "days", "business_days": True},
       {"type": "absence", "activity_a": a0, "bound_value": 30, "bound_unit": "minutes"},
       {"type": "response", "activity_a": a1, "activity_b": a1, "bound_value": 1, "bound_unit": "hours", "business_days": True}]
steps["comp.timed_declare"] = lambda: E_.check_timed_declare(df, _TD)
out = {}
for k, fn in steps.items():
    if only and not k.startswith(tuple(only.split(","))): continue
    t = time.perf_counter(); c = time.process_time()
    try:
        r = fn(); tag = ""
        if dump: out[k] = canon(r)
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, MemoryError)): raise
        tag = "EXC " + type(e).__name__ + ": " + str(e)[:70]
        if dump: out[k] = ("EXC", type(e).__name__, str(e)[:200])
    print(f"{name:12} {k:26} {time.perf_counter()-t:7.2f}s cpu {time.process_time()-c:7.2f} peak {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:6.0f}MB {tag}", flush=True)
if dump: pickle.dump(out, open(dump, "wb"))
