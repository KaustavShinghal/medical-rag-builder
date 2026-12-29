"""Post hoc replay of an empty-citation retry rule. No new model calls."""
from analyze import rows, DATA
from generate import generate
from score import score
import json


def replay():
    _,gold=generate()
    gold={g["qid"]:g for g in gold}
    # Same semantic unknown options as the prespecified scoring script.
    questions=[q for c in generate()[0] for q in c["questions"]]
    labels=("No current value","Actual use unclear","No outcome recorded","No assessment recorded",
            "No comparable pair of results","Order or later use not established","Plan or outcome not documented",
            "No clear sequence documented","Not recorded")
    unknown_choices={q["qid"]:[i for i,s in enumerate(q["options"]) if s in labels] for q in questions}
    assert all(len(c)==1 for c in unknown_choices.values())
    r=rows(DATA/"test-retrieval.jsonl")
    lookup={(x["qid"],x["arm"]):x for x in rows(DATA/"test-answers.jsonl")}
    base=[]
    spent=[]
    final=[]
    broad=[]
    for row in r:
        k=row["qid"]
        short,wide=lookup[k,"L"],lookup[k,"C"]
        base.append(wide)
        spent.append(short)
        broad.append(short)
        if short["answer"]["choice"] in unknown_choices[k]:
            broad.append(wide)
        # Observable at runtime, with no consultation of the answer key.
        if short["answer"]["citations"]==[]:
            spent.append(wide)
            final.append(wide)
        else:
            final.append(short)
    def summarize(items):
        return dict(requests=len(items),passages=sum(len(z["shown"]) for z in items),
            **{name:sum(z[name] for z in items) for name in ("input","output","microdollars","latency")})
    return dict(always_five=summarize(base),all_unknown=summarize(broad),adaptive=summarize(spent),
        saved_percent=100*(1-summarize(spent)["microdollars"]/summarize(base)["microdollars"]),
        strict=sum(score(gold[x["qid"]],x["answer"])["pass"] and
                   set(x["answer"]["citations"])<=set(x["shown"]) for x in final),
        extra_calls=len(spent)-len(final),repeated_gaps=sum(
            gold[x["qid"]]["refusal"] and x["arm"]=="C" for x in final),
        top_k_all={k:sum(set(gold[x["qid"]]["citations"])<=set(x["C"][:k]) for x in r) for k in (2,3,4,5)})


if __name__=="__main__":print(json.dumps(replay(),indent=2))
