"""gcmp.py <dirA> <dirB> [names]: golden_cmp with the ILP service result compared as sets."""
import sys, pickle, os
a, b = sys.argv[1], sys.argv[2]
names = sys.argv[3:] or sorted(f[:-4] for f in os.listdir(b) if f.endswith(".pkl"))
def norm_ilp(o):
    if isinstance(o, tuple) and len(o)==2 and o[0]=="dict":
        return ("dict", [(k, (("sorted", sorted(map(repr, v[1]))) if k in ("places","transitions","arcs") and isinstance(v, tuple) else norm_ilp(v))) for k, v in o[1]])
    if isinstance(o, tuple): return tuple(norm_ilp(i) for i in o)
    if isinstance(o, list): return [norm_ilp(i) for i in o]
    return o
bad = total = 0
for n in names:
    pa, pb = f"{a}/{n}.pkl", f"{b}/{n}.pkl"
    if not os.path.exists(pa): print(f"{n}: missing in {a}"); continue
    A, B = pickle.load(open(pa, "rb")), pickle.load(open(pb, "rb"))
    for k in B:
        if k not in A: print("only in B", n, k); continue
        total += 1
        x, y = A[k], B[k]
        if k == "svc.adv.ilp": x, y = norm_ilp(x), norm_ilp(y)
        if x != y:
            bad += 1; print(f"DIFF {n} {k}: {str(x)[:200]} | {str(y)[:200]}")
print(f"compared {total} steps, {bad} differ")
