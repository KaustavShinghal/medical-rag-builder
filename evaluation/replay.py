"""Exploratory analysis after unblinding. Perturb tie order without another model call."""
import hashlib
import json
import statistics as st
from collections import Counter
from analyze import rows, DATA
from generate import generate


def fuse(a, b, key, weight=1.0, constant=60):
    tally = {i: weight / (constant + n) for n,i in enumerate(b,1)}
    for n,i in enumerate(a,1):
        tally[i] += 1/(constant+n)
    return sorted(tally,key=lambda i:(-tally[i],key[i]))


def evaluate(trials=1000):
    cases,gold=generate()
    refs={g["qid"]:set(g["citations"]) for g in gold}
    ranks=rows(DATA/"test-retrieval.jsonl")
    original=[]
    weights=(0.5,0.9,1,1.1,2)
    constants=(1,10,30,60,100)
    by_weight=Counter()
    by_constant=Counter()
    ties=0
    for r in ranks:
        s=r["signals"]
        key={i:i for i in r["B"]}
        assert sorted(s["A_fts_score"],key=lambda i:(-s["A_fts_score"][i],i))==r["A"]
        assert sorted(s["B_cosine_distance"],key=lambda i:(s["B_cosine_distance"][i],i))==r["B"]
        assert fuse(r["A"],r["B"],key)==r["C"]
        ties+=len(set(s["A_fts_score"].values()))<len(r["A"])
        original.append(refs[r["qid"]]<=set(r["C"][:2]))
        for w in weights:
            by_weight[w]+=refs[r["qid"]]<=set(fuse(r["A"],r["B"],key,w)[:2])
        for k in constants:
            by_constant[k]+=refs[r["qid"]]<=set(fuse(r["A"],r["B"],key,1,k)[:2])
    # One reassignment per document shared by all questions about that history.
    # Preserve relative order of non-tied scores. The texts and gold stay unchanged.
    all_ids={i for r in ranks for i in r["B"]}
    success=Counter()
    totals=[]
    for seed in range(trials):
        key={i:hashlib.sha256(f"{seed}:{i}".encode("ascii")).digest() for i in all_ids}
        total=0
        for r in ranks:
            s=r["signals"]
            a=sorted(r["A"],key=lambda i:(-s["A_fts_score"][i],key[i]))
            b=sorted(r["B"],key=lambda i:(s["B_cosine_distance"][i],key[i]))
            ok=refs[r["qid"]]<=set(fuse(a,b,key)[:2])
            total+=ok
            success[r["qid"]]+=ok
        totals.append(total)
    return dict(trials=trials,lexical_score_ties=ties,initial=sum(original),
                min=min(totals),max=max(totals),median=st.median(totals),
                mean=st.mean(totals),distribution=dict(Counter(totals)),
                always=sum(n==trials for n in success.values()),never=sum(n==0 for n in success.values()),
                sensitive=sum(0<n<trials for n in success.values()),
                dense_weight=dict(by_weight),rrf_constant=dict(by_constant))


if __name__=="__main__":
    print(json.dumps(evaluate(),indent=2))
