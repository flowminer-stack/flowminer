import sys, os, random, hashlib, math
if os.environ.get("GOLD_EXT"): sys.path.insert(0, os.environ["GOLD_EXT"])
import flowminer_accel as rs, numpy as np
KEYS=["concept:name","time:timestamp","org:resource","amount","flag","n","note","x:y:z","","lifecycle:transition","id1","mix"]
def val(r, tag):
    if tag=="date": return r.choice(["2020-01-02T03:04:05Z","2021-12-31T23:59:59.123+02:00","bad","2020-01-02","1970-01-01T00:00:00.000000001-05:30",""])
    if tag=="int": return r.choice(["1","-5","  7 ","3.5","abc","9223372036854775807","99999999999999999999",""])
    if tag=="float": return r.choice(["1.5","-2e3","nan","inf","x","  4.25 ","0"])
    if tag=="boolean": return r.choice(["true","false","TRUE","1","0","yes"," true "])
    return r.choice(["a","b","A &amp; B","&lt;tag&gt;","x&#65;y","q&quot;q","it's","ünï","𝔘",""," sp ","&bogus;","line\nbreak","tab\there"])
def attr(r, depth=0, scope="event"):
    tag=r.choice(["string","string","string","date","int","float","boolean","id"]+(["list","container"] if depth<2 else []))
    key=r.choice(KEYS)
    q=r.choice(['"','"','"',"'"])
    parts=[]
    if r.random()<0.95: parts.append(f'key={q}{key}{q}')
    if tag not in("list","container") and r.random()<0.93:
        v=val(r,tag)
        if q=="'": v=v.replace("'","&apos;")
        else: v=v.replace('"',"&quot;") if "&quot;" not in v else v
        parts.append(f'value={q}{v}{q}')
    if r.random()<0.1: parts.append('extra="1"')
    if r.random()<0.1: parts.reverse()
    if r.random()<0.05: parts.append(f'key={q}dup{q}')
    sp=r.choice([" ","  ","\n\t"," "])
    pre=r.choice(["","","","xes:"]) if r.random()<0.1 else ""
    a=sp.join(parts)
    if r.random()<0.03: a=a.replace("=", " = ",1)
    form=r.random()
    if tag in("list","container"):
        kids="".join(attr(r,depth+1) for _ in range(r.randint(0,3)))
        if tag=="list" and r.random()<0.5: kids="<values>"+kids+"</values>"
        return f"<{tag} {a}>{kids}</{tag}>"
    if form<0.45: return f"<{pre}{tag} {a}/>"
    if form<0.9: return f"<{pre}{tag} {a}></{pre}{tag}>"
    if form<0.95: return f"<{tag} {a}> \n </{tag}>"
    return f"<{tag} {a}>"+"".join(attr(r,depth+1) for _ in range(r.randint(1,2)))+f"</{tag}>"
def doc(seed):
    r=random.Random(seed); out=['<?xml version="1.0"?><log xes.version="1.0">','<extension name="C" prefix="concept" uri="u"/>','<global scope="event"><string key="concept:name" value="U"/></global>','<string key="logattr" value="v"/>']
    for t in range(r.randint(0,6)):
        if r.random()<0.1: out.append("<trace/>"); continue
        if r.random()<0.1:
            out.append("<event>"+"".join(attr(r) for _ in range(r.randint(0,3)))+"</event>"); continue
        if r.random()<0.15: out.append(r.choice(["<!-- note -->","<!-- <trace> fake -->","<![CDATA[ <trace> ]]>","<!-- a <![CDATA[ b -->","<![CDATA[ <!-- ]]>"]))  # CMT
        out.append("<trace>")
        for _ in range(r.randint(0,4)): out.append(attr(r,scope="trace"))
        for e in range(r.randint(0,5)):
            if r.random()<0.05: out.append("<event/>"); continue
            out.append("<event>"+r.choice(["","\n","<!-- c -->"])+"".join(attr(r) for _ in range(r.randint(0,7)))+"</event>")
        if r.random()<0.2: out.append(attr(r,scope="trace"))
        out.append("</trace>")
    out.append("</log>")
    return "\n".join(out).encode()
def canon(o):
    if isinstance(o, np.ndarray):
        if o.dtype==object: return ("objarr", [canon(x) for x in o.tolist()])
        return ("arr", str(o.dtype), [canon(x) for x in o.tolist()])
    if isinstance(o, float): return "nan" if math.isnan(o) else repr(o)
    if isinstance(o, dict): return {k: canon(v) for k,v in o.items()}
    if isinstance(o, (list,tuple)): return ("objarr" if isinstance(o,list) else "t", [canon(x) for x in o])
    if hasattr(o,"isoformat"): return ("ts", o.value)
    return repr(o)
h=hashlib.sha1(); fails=0
lo,hi=int(sys.argv[1]),int(sys.argv[2])
import tempfile, gzip
for seed in range(lo,hi):
    d=doc(seed)
    try: res=repr(canon(rs.xes_read(d)))
    except Exception as e: res="ERR"
    if os.environ.get("PIECES"):
        for pb in (16, 200, 3000):
            try: r3=repr(canon(rs.xes_read(d, pb)))
            except Exception as e: r3="ERR"
            if r3!=res: fails+=1; print("PIECE DIFF", seed, pb)
    if len(sys.argv)>3 and hasattr(rs,"xes_read_path"):
        with tempfile.NamedTemporaryFile(suffix=".xes") as f:
            f.write(gzip.compress(d) if seed%2 else d); f.flush()
            try: res2=repr(canon(rs.xes_read_path(f.name)))
            except Exception as e: res2="ERR"
        if res2!=res: fails+=1; print("PATH DIFF", seed)
    h.update(res.encode())
    if os.environ.get("DUMP"): print(seed, hashlib.sha1(res.encode()).hexdigest()[:10])
print("digest", h.hexdigest(), "path diffs", fails)
