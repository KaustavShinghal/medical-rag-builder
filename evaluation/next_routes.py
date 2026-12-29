"""Read a disposable, already provisioned fictional evaluation via actual SDK stdio."""
from pathlib import Path
import hashlib
import json
import os
import re
import asyncio
import sys
from time import perf_counter
from psycopg.conninfo import make_conninfo
from retrieve import (validate_admin_dsn, validate_corpus, CODE_ROOT, ClientSession,
                      StdioServerParameters, stdio_client)


async def call(client, name, params):
    r=await client.call_tool(name, arguments=params)
    if r.is_error:raise RuntimeError("MCP refused "+name+" on a synthetic case.")
    return json.loads(r.content[0].text)


async def run(root, cases_file, out):
    if not __debug__:raise RuntimeError("Use assertions.")
    dsn=os.environ["MMB_ADMIN_DSN"]
    validate_admin_dsn(dsn)
    audit=json.loads((root/"run-audit.json").read_bytes())
    raw=cases_file.read_bytes()
    assert audit["completed"] and audit["cases_sha256"]==hashlib.sha256(raw).hexdigest()
    case_map={c["case_id"]:c for c in validate_corpus(json.loads(raw),"test")}
    baseline={r["qid"]:r for r in map(json.loads,(root/"results.jsonl").read_bytes().splitlines())}
    with out.open("x",encoding="utf-8") as summary:
        for idx,record in enumerate(audit["cases"],1):
            folder=(root/f"case-{idx:03d}").resolve()
            case=case_map[record["case_id"]]
            db=record["database"]
            assert re.fullmatch("mmb_eval_[0-9a-f]{12}_[0-9]{3}",db)
            role="mmb_read_"+db.removeprefix("mmb_eval_")
            assert role==record["reader_role"]
            env={"PRIVATE_DATA_ROOT":str(folder),"MEDRAG_MCP_POLICY":str(folder/"policy.json"),
                "MEDRAG_READ_DATABASE_URL":make_conninfo(dsn,dbname=db,user=role),
                "MEDRAG_RELEASE_ID":"synthetic-"+db,"MEDRAG_MCP_EMBEDDING_MODE":"local",
                "MEDRAG_MCP_MODEL_DIR":os.environ["MMB_MODEL_DIR"],
                "MMB_LOCAL_RERANKER":os.environ["MMB_LOCAL_RERANKER"],
                "PYTHONDONTWRITEBYTECODE":"1","PYTHONPATH":str(CODE_ROOT)}
            child=StdioServerParameters(command=sys.executable,args=["-m","medrag.local_mcp"],env=env,cwd=str(CODE_ROOT))
            allowed={d["id"]:d for d in case["documents"] if d["approved"]}
            async with stdio_client(child) as streams, ClientSession(*streams) as client:
                await client.initialize()
                tools=(await client.list_tools()).tools
                assert len(tools)==29 and all(t.annotations.read_only_hint and not t.annotations.destructive_hint and
                                               not t.annotations.open_world_hint for t in tools)
                assert len((await call(client,"get_tool_guide",{}))["workflows"])==16
                index=await call(client,"get_history_map",{})
                assert index["findings_in_view"]==len(allowed)
                walked=[]
                paged={}
                while True:
                    page=await call(client,"get_timeline",dict(limit=7,**paged))
                    walked.extend(t["source_id"] for t in page["items"])
                    if not page["next_cursor"]:break
                    paged={"cursor":page["next_cursor"]}
                assert set(walked)==set(allowed) and len(walked)==len(allowed)
                for q in case["questions"]:
                    ref=baseline[q["qid"]]
                    row={k:ref[k][:5] for k in "ABCE"}
                    assert all(set(val)<=set(allowed) for val in row.values())
                    row.update(qid=q["qid"],case_id=case["case_id"],inventory=len(walked),
                               C_seconds=ref["timing"]["C_total_seconds"],E_seconds=ref["timing"]["E_seconds"])
                    for arm in ("R","X"):
                        t=perf_counter()
                        found=await call(client,"find_evidence_set",dict(question=q["question"],limit=5,rerank=(arm=="X")))
                        row[arm+"_seconds"]=perf_counter()-t
                        assert found["snapshot_id"]==index["snapshot_id"] and found["eligible"]==len(allowed)
                        signals=found["ranking"]
                        assert "local_bge_cosine" in signals["modes"]
                        if arm=="X":assert signals["reranked"]==min(24,len(allowed)) and "local_bge_cross_encoder" in signals["modes"]
                        ids=[]
                        for x in found["items"]:
                            assert x["source_id"] in allowed and x["excerpt"]==allowed[x["source_id"]]["text"]
                            assert x["assertion_id"]=="a_"+x["source_id"]
                            ids.append(x["source_id"])
                        assert len(ids)==len(set(ids))==5
                        row[arm]=ids
                        row[arm+"_signals"]=signals
                    print(json.dumps(row,sort_keys=True),file=summary,flush=True)
            print("Validated through fictional history",idx,flush=True)


if __name__=="__main__":asyncio.run(run(*map(Path,sys.argv[1:])))
