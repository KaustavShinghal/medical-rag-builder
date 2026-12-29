"""Exploratory label-only baseline and attribution of the frozen context choices."""
from collections import Counter
from generate import generate
from analyze import DATA, rows
from score import score


def label_matches(case, q):
    return [d["id"] for d in case["documents"] if d["approved"] and d["concept"].casefold() in q["question"].casefold()]


def diagnostic():
    cases, truth=generate()
    gold={g["qid"]:g for g in truth}
    for split in ("dev","test"):
        r={x["qid"]:x for x in rows(DATA/(split+"-retrieval.jsonl"))}
        tally=Counter()
        for case in cases:
            if case["split"]!=split:continue
            for q in case["questions"]:
                found=label_matches(case,q)
                k=q["qid"]
                needed=set(gold[k]["citations"])
                tally["label count two"]+=len(found)==2
                tally["all required"]+=needed<=set(found)
                tally["same top two as tool"]+=set(found)==set(r[k]["E"][:2])
                tally["all citations eligible"]+=needed<=set(r[k]["validated"])
                for rank,i in enumerate(r[k]["E"][:5]):
                    origin=r[k]["signals"]["E"]["origin"][i]
                    if origin["tool"]=="investigate_history":tally["visible fallback"]+=1
                    if i in needed:tally[origin["tool"]]+=1
        for x in rows(DATA/(split+"-answers.jsonl")):
            qid=x["qid"]
            y=x["answer"]
            assert score(gold[qid],y)["pass"]==score(gold[qid],y,r[qid]["validated"])["pass"]
        print(split,dict(tally))


if __name__=="__main__":diagnostic()
