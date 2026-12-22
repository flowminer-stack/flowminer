"""cProfile one mining step: mine_prof.py <log> <step>"""
import sys, os, cProfile, pstats
sys.argv_saved = sys.argv[:]
log, step = sys.argv[1], sys.argv[2]
src = open(os.path.dirname(os.path.abspath(__file__)) + "/mine_t.py").read()
src = src[:src.index("out = {}")]
sys.argv = ["mine_t.py", log]
exec(src)
pr = cProfile.Profile(); pr.enable(); steps[step](); pr.disable()
rows = [(ct, tt, nc, fn, ln, nm) for (fn, ln, nm), (cc, nc, tt, ct, callers) in pstats.Stats(pr).stats.items()]
print(" -- app functions by cumtime")
for ct, tt, nc, fn, ln, nm in sorted(rows, reverse=True):
    if ("/app/" in fn or "flowminer" in nm) and ct > 0.05:
        print(f"  {ct:7.3f} {tt:7.3f} {nc:8d} {fn.split('/backend/')[-1]}:{ln} {nm}")
print(" -- top tottime")
for ct, tt, nc, fn, ln, nm in sorted(rows, key=lambda r: -r[1])[:12]:
    print(f"  {ct:7.3f} {tt:7.3f} {nc:8d} {fn.split('site-packages/')[-1].split('/backend/')[-1]}:{ln} {nm}")
