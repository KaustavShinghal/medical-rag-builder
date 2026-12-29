"""Offline scoring for the separate multi-visit retrieval experiments."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import random
import statistics as st
import subprocess
import sys
import tempfile
from collections import Counter,defaultdict
from math import ceil

HERE=Path(__file__).resolve().parent


def digest(f):
    return hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def compare(rows, key, left, right, k=5):
    grouped=defaultdict(list)
    tally=Counter()
    for row in rows:
        need=set(key[row["qid"]]["citations"])
        a=need<=set(row[left][:k])
        b=need<=set(row[right][:k])
        tally["both" if a and b else "left" if a else "right" if b else "neither"]+=1
        grouped[row["case_id"]].append(int(b)-int(a))
    assert all(len(v)==5 for v in grouped.values())
    diffs=[sum(grouped[z]) for z in sorted(grouped)]
    rng=random.Random(4081)
    dist=sorted(sum(rng.choices(diffs,k=len(diffs))) for _ in range(20000))
    return dict(tally=tally,profile_deltas=diffs,difference=sum(diffs),interval_counts=[dist[500],dist[19499]])


def validate(cases, gold, rows):
    assert len(cases)*5==len(rows)==len(gold)
    qmap={q["qid"]:c for c in cases for q in c["questions"]}
    refs={g["qid"]:g for g in gold}
    assert len(qmap)==len(rows) and qmap.keys()==refs.keys()=={r["qid"] for r in rows}
    for r in rows:
        c=qmap[r["qid"]]
        g=refs[r["qid"]]
        assert c["case_id"]==r["case_id"]==g["case_id"]
        eligible={x["id"] for x in c["documents"] if x["approved"]}
        assert len(eligible)==r["inventory"] and set(g["citations"])<=eligible
        assert len(set(g["citations"]))==len(g["citations"])>=1
        for arm in "ABCERX":
            assert set(r[arm])<=eligible and len(set(r[arm]))==len(r[arm])<=5
        assert r["R_signals"]["reranked"]==0
        assert r["X_signals"]["reranked"]==min(24,len(eligible))
    return refs


def metrics(cases,gold,rows):
    refs=validate(cases,gold,rows)
    summary={"n":len(rows),"profiles":len(cases),"documents":sum(len(c["documents"]) for c in cases),
             "targets":sum(len(x["citations"]) for x in gold),
             "required":Counter(len(x["citations"]) for x in gold),
             "tasks":Counter(x["task"] for x in gold)}
    for arm in "ABCERX":
        top2=top5=hit=0
        fractions=[]
        by_task=Counter()
        for row in rows:
            g=refs[row["qid"]]
            need=set(g["citations"])
            got=need.intersection(row[arm])
            top2+=need<=set(row[arm][:2])
            top5+=got==need
            hit+=bool(got)
            by_task[g["task"]]+=got==need
            fractions.append(len(got)/len(need))
        s=summary[arm]=dict(complete=top5,any=hit,top2=top2,mean_recall=st.mean(fractions),by_task=dict(by_task))
        if arm in "CERX":
            times=sorted(r[arm+"_seconds"] for r in rows)
            s.update(median=st.median(times),p95=times[ceil(.95*len(times))-1])
        pooled=defaultdict(set)
        dated={d["id"]:bool(d["date"]) for c in cases for d in c["documents"]}
        for r in rows:pooled[r["case_id"]].update(r[arm])
        s.update(distinct_ids=sum(map(len,pooled.values())),pooled_complete=sum(
            set(refs[r["qid"]]["citations"])<=pooled[r["case_id"]] for r in rows),
            undated_packets=sum(any(not dated[x] for x in r[arm]) for r in rows),
            by_required={i:sum(len(refs[r["qid"]]["citations"])==i and
                set(refs[r["qid"]]["citations"])<=set(r[arm]) for r in rows) for i in (1,2,3,4)})
    for pair in ("CR","ER","RX","CX","BR"):
        summary[pair]=compare(rows,refs,*pair)
    summary["cross_encoder_recommendation"]=("consider" if summary["RX"]["difference"]>=2 and
                                              summary["X"]["median"]<2 else "experimental")
    return summary


def reader_trial(cases,gold):
    key={x["qid"]:x for x in gold}
    records=list(map(json.loads,(HERE/"data/reader-trial.jsonl").read_bytes().splitlines()))
    bycase={c["case_id"]:c for c in cases}
    assert len(records)==len(bycase)==len({r['case_id'] for r in records})
    match=0
    counts=Counter()
    exposure=[]
    ids=set()
    for rec in records:
        case=bycase[rec["case_id"]]
        allowed={d["id"] for d in case["documents"] if d["approved"]}
        observed={z for t in rec['calls'] for z in t["sources"]}
        assert observed<=allowed and set(rec["choices"])=={q["qid"] for q in case["questions"]}
        counts.update(t["tool"] for t in rec["calls"])
        exposure.append(len(observed))
        for q,selected in rec["choices"].items():
            assert set(selected)<=observed and len(selected)==len(set(selected))
            ids.update(selected)
            match+=set(key[q]["citations"])==set(selected)
    return dict(n=len(key),correct=match,distinct_cited=len(ids),
                exposed=sum(exposure),eligible=sum(d["approved"] for c in cases for d in c["documents"]),
                calls=dict(counts),readers=len(set(r["reader"] for r in records)))


def evaluate():
    frozen=read(HERE/"next_freeze.json")
    summary={}
    with tempfile.TemporaryDirectory() as tmp:
        for trial,generator in (("development","stress.py"),("holdout","holdout/generator.py")):
            folder=Path(tmp)/trial
            if trial=="holdout":
                from holdout.generator import output_bytes
                folder.mkdir()
                for filename,data in output_bytes().items():
                    assert filename in ("gold.json","cases.json")
                    (folder/filename).write_bytes(data)
            else:
                subprocess.run([sys.executable,"-I","-B",str(HERE/generator),str(folder)],check=True,
                               stdout=subprocess.DEVNULL)
            if trial=="holdout":
                for path,expected in frozen["files"].items():
                    if path in {"holdout/cases.json","holdout/gold.json"}:p=folder/Path(path).name
                    elif path.startswith("holdout/"):p=HERE/path
                    else:p=HERE.parent/path
                    if digest(p)!=expected:raise ValueError("Freeze mismatch: "+path)
            rankings=list(map(json.loads,(HERE/"data"/("next-"+trial+".jsonl")).read_bytes().splitlines()))
            summary[trial]=metrics(read(folder/"cases.json"),read(folder/"gold.json"),rankings)
            if trial=="holdout":summary["reader_trial"]=reader_trial(read(folder/"cases.json"),read(folder/"gold.json"))
    return summary


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions for verification.")
    print(json.dumps(evaluate(),indent=2))
