"""merge_gold.py <into-dir> <from-dir>: add the steps recorded in <from-dir> to the pickles of
<into-dir>, for baselines of steps added to mine_t.py or golden.py after the first recording."""
import os, pickle, sys
into, src = sys.argv[1], sys.argv[2]
for f in sorted(os.listdir(src)):
    if not f.endswith(".pkl"): continue
    new = pickle.load(open(f"{src}/{f}", "rb"))
    old = pickle.load(open(f"{into}/{f}", "rb")) if os.path.exists(f"{into}/{f}") else {}
    clash = [k for k in new if k in old and old[k] != new[k]]
    if clash: print(f"{f}: differs from what is there, left alone:", clash)
    old.update({k: v for k, v in new.items() if k not in clash})
    pickle.dump(old, open(f"{into}/{f}", "wb"))
    print(f"{f}: {len(new)} steps merged, {len(old)} in all")
