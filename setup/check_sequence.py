"""Exercise actual multi-visit queries on a NEW disposable local database only."""
import sys
import os
import re
from pathlib import Path
import json
import asyncio
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from medrag.builder_profile import (Profile,add_document,identity_decision,
                                    make_draft,review_assertion,review_fields)
from medrag.builder_release import publish

ENTRIES=[
    ("2024-02-03","2024-02-04","Walking distance","Unassisted morning distance 100 m"),
    ("2024-02-07","2024-02-10","Walking distance","Unassisted morning distance 110 m"),
    ("2024-02-08","2024-02-09","Walking distance","Assisted afternoon distance 130 m"),
    ("2024-02-12","2024-02-13","Course","Group course began in the afternoon"),
    ("2024-02-12","2024-02-13","Walking distance","Unassisted morning distance 120 m"),
    ("2024-02-15","2024-02-17","Walking distance","Unassisted morning distance 140 m"),
    ("2024-02-15","2024-02-17","Walking distance","Unassisted morning distance 135 m"),
    ("2024-02-16","2024-02-17","Walking distance","Unassisted morning distance 145 m"),
]


async def check(folder,database,config,encoder=None):
    if not re.fullmatch(r"mmb_check_[a-z0-9]{1,14}",database) or not folder.is_absolute() or folder.exists():
        raise ValueError("Use a fresh synthetic test database and a new absolute profile location.")
    p=Profile.create(folder,"Fictional movement notes",fictional=True)
    with p.state(write=True) as state:
        for i,(day,report,concept,line) in enumerate(ENTRIES):
            doc,_=add_document(p,state,f"fictional-visit-{i}.txt",
                f"Fictional check {i}\nObserved {day}\nIssued {report}\n{line}\n".encode())
            page=doc["pages"][0]
            identity_decision(p,doc,page,decision="patient",reviewer="Fixture",basis="Fictional exercise",checked_original=True)
            value=line.split()[-2] if concept=="Walking distance" else None
            entry=make_draft(state,doc,page,concept=concept,kind="observation",status="reported",excerpt=line,
                raw_value=value,raw_unit="m" if value else None,raw_date=day,date_role="event",report_day=report)
            review_assertion(p,state,entry,decision="approve",reviewer="Fixture",
                             confirmed=set(review_fields(entry["revisions"][-1])),checked_original=True)
    with p.state() as s:
        assert publish(p,s,database,encoder)["approved"]==8
    child=StdioServerParameters(command=sys.executable,args=["-I","-B",str(Path(__file__).resolve().with_name("reader.py")),
        str(folder),str(config)],env={})
    async with stdio_client(child) as streams,ClientSession(*streams) as client:
        await client.initialize()
        async def call(name,**kwargs):
            result=await client.call_tool(name,arguments=kwargs)
            assert not result.is_error,name
            return json.loads(result.content[0].text)
        table=await call("get_history_map")
        assert table["findings_in_view"]==8 and table["eligible"]==2
        course=(await call("get_record_series",concepts=["Course"]))["items"][0]
        aid=course["assertion_id"]
        current=await call("find_evidence_set",question="When did the group course begin?",limit=3)
        assert aid in [x["assertion_id"] for x in current["items"]]
        before=await call("get_record_series",concepts=["Walking distance"],as_of="2024-02-09")
        assert [i["raw_value"] for i in before["items"]]==["100","130"]
        args=dict(concepts=["Walking distance"],require_terms=["unassisted","morning"],unit="m",anchor_id=aid,limit=2)
        q=await call("get_event_neighbors",**args)
        assert [x["side"] for x in q["items"]]==["before","same_day"]
        assert q["items"][0]["raw_value"]=="110" and q["nearest_before_days"]==5 and q["nearest_after_days"]==3
        extra=await call("get_event_neighbors",**args,cursor=q["next_cursor"])
        assert {x["raw_value"] for x in extra["items"]}=={"135","140"}
        assert extra["next_cursor"] is None
        print("Verified reference event, filters, report availability, source coverage, same-day grouping, ties and pagination.")


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions.")
    asyncio.run(check(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4]) if len(sys.argv)>4 else None))
