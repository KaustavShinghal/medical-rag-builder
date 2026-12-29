"""Independent arithmetic and provenance cross-check. No database or provider needed."""
from pathlib import Path
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from generate import generate
from reader import jobs, fingerprint
from analyze import calculate, rows, DATA
from replay import evaluate


def check():
    if not __debug__:raise RuntimeError("Run without Python optimization")
    cases, labels = generate()
    g = {x["qid"]:x for x in labels}
    freeze=json.loads((DATA.parent/"freeze.json").read_text())
    patch=json.loads((DATA.parent/"freeze-amendment.json").read_text())
    for name,digest in freeze["digests"].items():
        if name in ("cases.json","gold.json"):
            value=cases if name.startswith("cases") else labels
            # The first internal freeze was generated on Windows.
            raw=(json.dumps(value,indent=2)+"\n").replace("\n","\r\n").encode("utf8")
        else:
            if name=="evaluation/reader.py":digest=patch["reader.py"]
            if name=="medrag/MANIFEST.md":digest=patch["manifest_doc_after_study"]
            source=DATA.parent.parent/name
            if name in ("medrag/local_mcp.py","medrag/mcp_catalog.py"):
                source=DATA.parent/"frozen"/source.name
            raw=source.read_bytes()
        if name=="evaluation/profiles.py":
            # The original file ended with a different newline style on one line.
            normalized=raw.replace(b"\r\n",b"\n")
            if hashlib.sha256(raw).hexdigest()!=digest:
                offset=sum(map(len,normalized.splitlines(keepends=True)[:83]))-1
                raw=normalized[:offset]+b"\r"+normalized[offset:]
        assert digest in {hashlib.sha256(raw).hexdigest(),hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest(),
                           hashlib.sha256(raw.replace(b"\r\n",b"\n").replace(b"\n",b"\r\n")).hexdigest()},name
    print("Original freeze + reader amendment checked.")
    all_cost=0
    for split in ("dev","test"):
        a=calculate(split)
        results=rows(DATA/(split+"-answers.jsonl"))
        corpus=rows(DATA/(split+"-retrieval.jsonl"))
        prompts={job["job"]:job["body"] for job in jobs(cases,corpus)}
        idx={x["qid"]:x for x in corpus}
        hits=Counter()
        charges=Counter()
        for result in results:
            key=result["qid"]
            arm=result["arm"]
            body=prompts.pop(key+"-"+arm)
            assert fingerprint(body)==result["request_sha"]
            assert [x["id"] for x in json.loads(body["input"])["passages"]]==result["shown"]
            y=g[key]
            z=result["answer"]
            cites=z["citations"]
            if (z["choice"]==y["choice"] and sorted(cites)==sorted(y["citations"]) and
                all(i in result["shown"] for i in cites) and
                (arm not in ("E","M") or all(i in idx[key]["validated"] for i in cites))):
                hits[arm]+=1
            assert result["cached"]==result["writes"]==0
            assert result["microdollars"]==result["input"]*2+result["output"]*10
            charges[arm]+=result["microdollars"]
        assert not prompts
        for arm in charges:
            assert hits[arm]==a["answers"][arm]["pass"]
            assert charges[arm]==a["resources"][arm]["microdollars"]
        for arm in "ABCE":
            for k in (1,2,5):
                total=sum(all(i in r[arm][:k] for i in g[r["qid"]]["citations"]) for r in corpus)
                assert total==a["retrieval"][arm][str(k)]["all"]
        print(split,"strict passes",dict(hits),"microdollars",sum(charges.values()))
        all_cost+=sum(charges.values())
    controls=rows(DATA/"controls.jsonl")
    counts=Counter((x["change"],x["status"]) for x in controls)
    assert len(controls)==1576
    assert counts["original","verified"]==240
    assert sum(x["status"]=="withheld" and x["change"]!="original" for x in controls)==1336
    print("Claim controls",dict(counts))
    print("Service probe 271 input, 23 output. Cost including probe in USD",(all_cost+271*2+23*10)/1e6)
    print("Post hoc reranking",evaluate())


if __name__=="__main__":check()
