"""Post hoc exhaustive operator review controls. Use the disposable research cluster only."""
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
            scoped={x["id"]:x for x in case["documents"] if x["approved"]}
            async with stdio_client(child) as streams, ClientSession(*streams) as session:
                await session.initialize()
                token=None
                ordered=[]
                sizes=[]
                while True:
                    params={"limit":5}
                    if token:params["cursor"]=token
                    got=await session.call_tool("get_timeline",arguments=params)
                    assert not got.is_error
                    body=json.loads(got.content[0].text)
                    assert body["coverage"]["eligible_for_pagination"]==len(scoped)
                    items=body["items"]
                    assert items
                    sizes.append(len(items))
                    for rec in items:
                        src=rec["source_id"]
                        assert src in scoped and src not in ordered
                        doc=scoped[src]
                        if doc["date"]:
                            assert rec["date"]["start_date"]==doc["date"]
                        else:assert rec["date_status"]=="undated"
                        read=await session.call_tool("get_evidence",arguments={"assertion_id":rec["assertion_id"]})
                        assert not read.is_error
                        item=json.loads(read.content[0].text)["item"]
                        assert item["source_id"]==src and item["excerpt"]==doc["text"]
                        ordered.append(src)
                    token=body["next_cursor"]
                    if not token:break
                assert set(ordered)==set(scoped)
                print(json.dumps({"case_id":case["case_id"],"page_sizes":sizes,"verified_source_ids":ordered}),file=log,flush=True)
                print("Checked",idx,flush=True)


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions.")
    asyncio.run(test(*map(Path,sys.argv[1:])))
