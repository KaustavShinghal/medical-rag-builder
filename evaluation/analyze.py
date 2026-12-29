"""Recalculate the synthetic study, including exact paired differences and eligibility checks."""
import json
import math
import random
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path
from score import score
from generate import generate

HERE = Path(__file__).resolve().parent
DATA = HERE / 'data'


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def bootstrap(a, b):
    by = defaultdict(list)
    table = Counter()
    for k in sorted(a.keys() & b.keys()):
        l, r = a[k], b[k]
        by[l["family"]].append(int(r["pass"]) - int(l["pass"]))
        table["both" if l["pass"] and r["pass"] else "right" if r["pass"] else "left" if l["pass"] else "neither"] += 1
    assert all(len(x)==10 for x in by.values())
    rng = random.Random(4081)
    diffs = [sum(by[k]) for k in sorted(by)]
    n = len(diffs)
    draws = sorted(sum(rng.choices(diffs, k=n)) for _ in range(20000))
    return {"denominator": n*10, "right_minus_left":sum(diffs), "delta_interval_counts":[draws[500],draws[19499]],
            "families":dict(zip(sorted(by),diffs)), "pairs":dict(table)}


def retrieval(ranks, gold, key, k):
    cover = []
    for r in ranks:
        g = set(gold[r["qid"]]["citations"])
        packet = r[key][:k]
        first = next((1/i for i,s in enumerate(packet,1) if s in g),0)
        cover.append((g<=set(packet),bool(first),len(g.intersection(packet))/len(g),first))
    a,b,c,d = zip(*cover)
    return dict(n=len(a),all=sum(a),any=sum(b),mean_recall=st.mean(c),mrr=st.mean(d))


def times(data):
    v=sorted(data)
    return {"n":len(v),"median":st.median(v),"p95":v[math.ceil(.95*len(v))-1],"total":sum(v)}


def arm_metrics(arm):
    r = list(arm.values())
    pairs = defaultdict(list)
    for x in r:
        pairs[x["family"],x["task"]].append(x)
    out = {"n":len(r)}
    for k in ("correct","exact_citations","pass","validated","complete","visible","abstains","malformed","unseen","unverified","withheld_by_gate"):
        out[k]=sum(x[k] for x in r)
    for name,group in (("refusal",[x for x in r if x["refusal"]]),("answerable",[x for x in r if not x["refusal"]]),
                       ("one_source",[x for x in r if len(x["citations"])==1]),("two_source",[x for x in r if len(x["citations"])==2]),
                       ("attempted",[x for x in r if not x["abstains"] and not x["malformed"]]),
                       ("complete_context",[x for x in r if x["complete"]])):
        out[name]={"n":len(group),"pass":sum(x["pass"] for x in group),"choice_correct":sum(x["correct"] for x in group),
                   "refusal_options_selected":sum(x["abstains"] for x in group)}
    for change,key in [(True,"decisive"),(False,"stable")]:
        sub = [(x,y) for x,y in pairs.values() if x["changed"]==change]
        out[key]=dict(n=len(sub),both_choices=sum(x["correct"] and y["correct"] for x,y in sub),
                      both_strict=sum(x["pass"] and y["pass"] for x,y in sub),
                      expected_direction=sum((x["selected"]!=y["selected"])==change and x["selected"] is not None and y["selected"] is not None for x,y in sub))
    counts=Counter()
    for x in r:
        if x["pass"]: continue
        counts["format" if x["malformed"] else "insufficient retrieval" if not x["complete"] else
               "wrong choice" if not x["correct"] else "citation mismatch" if not x["exact_citations"] else "gate"]+=1
    out["disjoint_failures"]=dict(counts)
    return out


def calculate(split="test"):
    cases, answers = generate()
    gold = {g["qid"]:g for g in answers if g["split"]==split}
    questions={q["qid"]:q for c in cases if c["split"]==split for q in c["questions"]}
    official={c["case_id"]:[d["id"] for d in c["documents"] if d["approved"]] for c in cases}
    rankings=rows(DATA/(split+"-retrieval.jsonl"))
    runs=rows(DATA/(split+"-answers.jsonl"))
    index={r["qid"]:r for r in rankings}
    assert len(rankings)==len(index)==len(gold) and index.keys()==gold.keys()
    result={"retrieval":{},"answers":{},"paired":{},"resources":{}}
    verdicts=defaultdict(dict)
    for key in "ABCE":
        result["retrieval"][key]={str(k):retrieval(rankings,gold,key,k) for k in (1,2,5)}
    for a in runs:
        qid=a["qid"]; b=a["arm"]; r=index[qid]; g=gold[qid]
        selected=a["answer"] or {}
        ids=selected.get("citations",[])
        rendered=list(official[r["case_id"]]) if b=="F" else r[{"L":"C","M":"E"}.get(b,b)][:2 if b in "LM" else 5]
        assert rendered==a["shown"] and set(rendered)<=set(official[r["case_id"]])
        assert qid not in verdicts[b]
        opts=questions[qid]["options"]
        # Each question contains an explicit unknown alternative, regardless of gold.
        unknown=[i for i,o in enumerate(opts) if o.lower().startswith(("not recorded","no current value","actual use unclear","no outcome recorded","no assessment recorded","not established","not stated","unknown","not documented","not reported","not determinable","unclear","not available","no comparable pair","order or later","plan or outcome","no clear sequence"))]
        if len(unknown)!=1:raise ValueError((qid,opts))
        assert (unknown[0]==g["choice"])==g["refusal"], (qid,opts)
        for arm in ([b,"D"] if b=="E" else [b]):
            visible=bool(ids) and set(ids)<=set(rendered)
            v=score(g,selected,r["validated"] if arm in ("E","M") else None)
            v["pass"]=v["pass"] and visible
            verdicts[arm][qid]={**g,**v,"complete":set(g["citations"])<=set(rendered),"visible":visible,
                "abstains":selected.get("choice")==unknown[0],"selected":selected.get("choice"),
                "malformed":not bool(a["answer"]),"unseen":bool(set(ids)-set(rendered)),
                "unverified":bool(set(ids)-set(r["validated"])),
                "withheld_by_gate":arm in ("E","M") and bool(ids) and not v["validated"]}
    assert len(runs)==(540 if split=="test" else 40)
    for arm,val in sorted(verdicts.items()):
        result["answers"][arm]=arm_metrics(val)
        if arm=="D":continue
        jobs=[x for x in runs if x["arm"]==arm]
        result["resources"][arm]={"calls":len(jobs),"latency":times(x["latency"] for x in jobs if x["latency"] is not None),
            "passages":sum(len(x["shown"]) for x in jobs),**{k:sum(x[k] for x in jobs) for k in ("input","output","cached","writes","reasoning","microdollars")}}
    for a,b in (("C","E"),("D","E"),("L","M"),("C","F"),("E","F")):
        if b in verdicts:result["paired"][a+b]=bootstrap(verdicts[a],verdicts[b])
    result["timing"]={k:times(r["timing"][k] for r in rankings) for k in rankings[0]["timing"]}
    result["tools"]=dict(sum((Counter(x["mcp_question_tool_calls"]) for x in rankings),Counter()))
    result["modes"]=dict(Counter(k for r in rankings for k in r["signals"]["E"]["question_context_search_modes"]))
    return result


if __name__=="__main__":
    print(json.dumps({s:calculate(s) for s in ("dev","test")},indent=2,sort_keys=True))
