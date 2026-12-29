"""Source coverage on the separate repeated-visit challenge, using saved rankings."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import statistics
from diagnostics import label_matches

D=Path(__file__).resolve().parent


def summarize(directory, ranked):
    cases=json.loads((directory/'cases.json').read_bytes())
    key=json.loads((directory/'gold.json').read_bytes())
    assert len(cases)==8 and len(key)==40
    byq={q['qid']:(c,q) for c in cases for q in c['questions']}
    rankings={r['qid']:r for r in ranked}
    assert len(rankings)==len(ranked)==len(byq)==40
    assert set(rankings)==set(byq)=={x['qid'] for x in key}
    if len(sys.argv)==1:
        walked={r["case_id"]:r for r in map(json.loads,(D/"data/timeline.jsonl").read_bytes().splitlines())}
        assert len(walked)==8
        for case in cases:
            measured=walked[case["case_id"]]
            assert measured["page_sizes"]==[5,5,5,4]
            ids=measured["verified_source_ids"]
            assert len(ids)==19 and set(ids)=={d["id"] for d in case["documents"] if d["approved"]}
        assert all(set(x["citations"])<=set(walked[x["case_id"]]["verified_source_ids"]) for x in key)
        print("All 152 approved source IDs were reached by 32 pages and exact excerpt checks.")
    samples=[]
    for g in key:
        k=g['qid']
        c,q=byq[k]
        wanted=set(g['citations'])
        allowed={d['id'] for d in c['documents'] if d['approved']}
        assert wanted and wanted<=allowed
        r=rankings[k]
        assert r["case_id"]==c["case_id"]==g["case_id"]
        for arm in ('A','B','C','E','label','union'):
            if arm=='label':docs=label_matches(c,q)
            elif arm=='union':docs=list(dict.fromkeys(r['C'][:5]+r['E'][:5]))
            else:docs=r[arm]
            assert set(docs)<=allowed and len(docs)==len(set(docs))
            packet=docs if arm in ('label','union') else docs[:5]
            samples.append(dict(qid=k,arm=arm,task=g['task'],n=len(packet),
                all2=wanted<=set(docs[:2]),complete=wanted<=set(packet),
                any_hit=bool(wanted.intersection(packet)),frac=len(wanted.intersection(packet))/len(wanted)))
    result={}
    for arm in ('A','B','C','E','label','union'):
        part=[x for x in samples if x['arm']==arm]
        result[arm]={'n':len(part),'all_at_two':sum(x['all2'] for x in part) if arm in ('A','B','C','E') else None,
          'complete':sum(x['complete'] for x in part),'any':sum(x['any_hit'] for x in part),
          'mean_sources':statistics.mean(x['n'] for x in part),'recall':statistics.mean(x['frac'] for x in part),
          'groups':{t:sum(x['complete'] for x in part if x['task']==t) for t in sorted({x['task'] for x in part})}}
    return {'tasks':dict(Counter(x['task'] for x in key)), 'required':dict(Counter(len(x['citations']) for x in key)),
            'histories':len(cases),'documents':sum(len(c['documents']) for c in cases),'results':result}


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/"synthetic"
        subprocess.run([sys.executable,"-I","-B",str(D/"stress.py"),str(p)],check=True)
        path=Path(sys.argv[1]) if len(sys.argv)==2 else D/"data/stress-retrieval.jsonl"
        print(json.dumps(summarize(p,[json.loads(x) for x in path.read_bytes().splitlines()]),indent=2))
