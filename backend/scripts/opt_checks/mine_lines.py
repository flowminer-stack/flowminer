"""Wall time per line of app code for one mining step: mine_lines.py <log> <step> [min-seconds]

Time spent in pandas, numpy or the extension counts for the app line that called it.
Slower than a normal run (a trace call per line), so read the shares, not the totals.
"""
import sys, os, time, linecache
log, step = sys.argv[1], sys.argv[2]
floor = float(sys.argv[3]) if len(sys.argv) > 3 else 0.05
src = open(os.path.dirname(os.path.abspath(__file__)) + "/mine_t.py").read()
src = src[:src.index("out = {}")]
sys.argv = ["mine_t.py", log]
exec(src)
APP = os.sep + "app" + os.sep
prev = [None, 0.0]; acc = {}
def note(key):
    now = time.perf_counter()
    if prev[0] is not None:
        acc[prev[0]] = acc.get(prev[0], 0.0) + now - prev[1]
    prev[0] = key; prev[1] = time.perf_counter()
def local(frame, ev, arg):
    if ev == "line":
        note((frame.f_code.co_filename, frame.f_lineno))
    elif ev == "return":
        b = frame.f_back
        note((b.f_code.co_filename, b.f_lineno) if b is not None and APP in b.f_code.co_filename else None)
    return local
def tr(frame, ev, arg):
    if APP in frame.f_code.co_filename:
        note((frame.f_code.co_filename, frame.f_lineno))
        return local
sys.settrace(tr); steps[step](); sys.settrace(None)
total = sum(acc.values())
print(f"total {total:.2f}s")
for (fn, ln), t in sorted(acc.items(), key=lambda kv: -kv[1]):
    if t < floor: break
    print(f"{t:7.3f}s {fn.split(APP)[-1]}:{ln:<5} {linecache.getline(fn, ln).strip()[:110]}")
