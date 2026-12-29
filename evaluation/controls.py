"""Post hoc structured-claim controls. Use the disposable research cluster only."""
import asyncio
import json
import os
from datetime import date, timedelta
from pathlib import Path
import re
import sys
from psycopg.conninfo import make_conninfo
from retrieve import (ClientSession, StdioServerParameters, stdio_client, validate_admin_dsn,
                      literal_claim, assertion_id, validate_corpus, CODE_ROOT)


async def test(root, cases, destination):
    dsn=os.environ["MMB_ADMIN_DSN"]
    validate_admin_dsn(dsn)
    audit=json.loads((root/"run-audit.json").read_bytes())
    assert audit["completed"] and audit["split"]=="test"
    histories={c["case_id"]:c for c in validate_corpus(json.loads(cases.read_bytes()),"test")}
    with destination.open("x",encoding="utf-8") as log:
        for idx,report in enumerate(audit["cases"],1):
            case=histories[report["case_id"]]
            folder=(root/f"case-{idx:03d}").resolve()
            db=report["database"]
            assert re.fullmatch("mmb_eval_[0-9a-f]{12}_[0-9]{3}",db)
            role="mmb_read_"+db.removeprefix("mmb_eval_")
            assert role==report["reader_role"]
            env={"PRIVATE_DATA_ROOT":str(folder),"MEDRAG_MCP_POLICY":str(folder/"policy.json"),
                 "MEDRAG_READ_DATABASE_URL":make_conninfo(dsn,dbname=db,user=role),
                 "MEDRAG_RELEASE_ID":"synthetic-"+db, "MEDRAG_MCP_EMBEDDING_MODE":"lexical",
                 "PYTHONDONTWRITEBYTECODE":"1","PYTHONPATH":str(CODE_ROOT)}
            child=StdioServerParameters(command=sys.executable,args=["-m","medrag.local_mcp"],env=env,cwd=str(CODE_ROOT))
            docs=case["documents"]
            dated=[d for d in docs if d["date"] and d["approved"]]
            other=next(d for d in docs if not d["approved"])
            loose=next(d for d in docs if not d["date"])
            edits=[]
            for d in dated:
                valid=literal_claim(d)
                another=next(x for x in dated if x["concept"]!=d["concept"])
                changes={"original":{},"day":{"date":str(date.fromisoformat(d["date"])-timedelta(days=1))},
                         "role":{"date_role":"consultation" if d["date_role"]=="specimen" else "specimen"},
                         "status":{"expected_status":"negated" if d["status"]!="negated" else "confirmed"},
                         "other_source":{"assertion_ids":[assertion_id(another["id"])]},
                         "current":{"temporal_scope":"current"}}
                if d["raw_value"] is not None:
                    changes.update(unit={"raw_unit":"other units"}, value={"raw_value":"999999"})
                for tag,patch in changes.items():
                    edits.append((tag,d["id"],valid|patch))
            edits.extend([("other_person",other["id"],literal_claim(other)),
                          ("invented_day",loose["id"],literal_claim(loose)|{"date":dated[0]["date"]})])
            async with stdio_client(child) as streams, ClientSession(*streams) as session:
                await session.initialize()
                for start in range(0,len(edits),6):
                    batch=edits[start:start+6]
                    res=await session.call_tool("review_clinical_claims",arguments={"claims":[x[2] for x in batch]})
                    assert not res.is_error
                    checks=json.loads(res.content[0].text)["checks"]
                    for j,((tag,src,claim),v) in enumerate(zip(batch,checks,strict=True)):
                        assert j==v["claim_index"]
                        log.write(json.dumps({"case_id":case["case_id"],"source":src,"change":tag,
                            "status":v["status"],"reasons":v["reasons"]})+"\n")
            log.flush()
            print("Checked",idx,flush=True)


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions.")
    asyncio.run(test(*map(Path,sys.argv[1:])))
