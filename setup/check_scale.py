"""A 1,000-file functional rehearsal. Requires a new disposable mmb_check_ database.

Only generated plain text is admitted. Outputs are aggregate counts and durations.
No provider, inference service or network connection is used.
"""
from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import asyncio
import sys
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from medrag.builder_profile import Profile, add_document, identity_decision, make_draft, review_assertion, review_fields
from medrag.builder_release import backup, restore, publish, release_payload


def seed(p):
    with p.state(write=True) as state:
        for n in range(1000):
            # Cycle through labels and years. Do not use any personal records.
            day = date(2011,1,1) + timedelta(days=5*n)
            issue = day+timedelta(days=2)
            label = "Demo measure "+chr(65+n%10)
            span = f"{label} = {n+2000} units"
            undated = (n//10)%20==1
            held = (n//10)%20==0
            text = f"FICTIONAL CHECK {n:04}\n{span}\n"
            dates={}
            if not undated:
                text+=f"Draw {day}\nReport {issue}\n"
                dates=dict(raw_date=str(day),date_role="specimen",report_day=str(issue))
            doc,duplicate=add_document(p,state,f"case-{n:04}.txt",text.encode())
            assert not duplicate
            page=doc["pages"][0]
            identity_decision(p,doc,page,decision="patient",reviewer="Synthetic",basis="Generated fixture",checked_original=True)
            draft=make_draft(state,doc,page,concept=label,kind="lab_result",status="reported",
                raw_value=str(n+2000),raw_unit="units",excerpt=span,**dates)
            if not held:
                review_assertion(p,state,draft,decision="approve",reviewer="Synthetic",
                    confirmed=set(review_fields(draft["revisions"][0])),checked_original=True)
        doc,dup=add_document(p,state,"alias.txt",p.check_original(state["documents"][100]["sha256"]))
        assert dup and len(state["documents"])==1000


def server(profile,config):
    return StdioServerParameters(command=sys.executable,args=["-I","-B",str(Path(__file__).resolve().with_name("reader.py")),
        str(profile.root),str(config)],env={})


async def call(client,name,**kw):
    v=await client.call_tool(name,arguments=kw)
    if v.is_error:raise ValueError("Unexpected refusal from "+name)
    return json.loads(v.content[0].text)


async def exercise(parent,db,config):
    if (not re.fullmatch(r"mmb_check_[a-z0-9]{1,14}",db) or not parent.is_absolute() or
        not config.is_absolute() or parent.exists()):
        raise ValueError("Use a new synthetic working folder, database and absolute reader file.")
    start=perf_counter()
    times={}
    parent.mkdir(mode=0o700)
    p=Profile.create(parent/"synthetic","Scale fixture",fictional=True)
    seed(p)
    times["stage"]=perf_counter()-start
    print("Prepared 1,000 fictional originals.",flush=True)
    with p.state() as state:
        expected=release_payload(p,state)
        grants={x["assertion_id"] for x in expected[1]["approvals"]}
        assert len(grants)==950
        def timed(label,action):
            t=perf_counter()
            result=action()
            times[label]=perf_counter()-t
            print(label,"checked",flush=True)
            return result
        a=timed("publish",lambda:publish(p,state,db))
        assert a["approved"]==950
        a=timed("replay",lambda:publish(p,state,db))
        assert not any(a["inserted"].values())
        assert timed("profile_backup",lambda:backup(p,state,parent/"fictional.zip"))["verified"]
        assert timed("profile_restore",lambda:restore(parent/"fictional.zip",parent/"restored"))["restored"]
        restored=Profile(parent/"restored")
        with restored.state() as check:
            assert len(check["documents"])==1000 and release_payload(restored,check)==expected
    observed=set()
    roles=Counter()
    pages=0
    t=perf_counter()
    async with stdio_client(server(p,config)) as streams, ClientSession(*streams) as client:
        await client.initialize()
        index=await call(client,"get_history_map")
        assert index["findings_in_view"]==950 and len(index["items"])==10
        assert all(x["findings"]==95 and x["other_date_basis_or_uncertain"]==5 for x in index["items"])
        cursor=None
        while True:
            request=dict(limit=25)
            if cursor:request["cursor"]=cursor
            page=await call(client,"get_record_series",concepts=["Demo measure "+chr(65+i) for i in range(8)],**request)
            assert page["eligible"]==760
            for x in page["items"]:
                assert x["assertion_id"] in grants and x["assertion_id"] not in observed
                observed.add(x["assertion_id"])
                roles[x["date_status"]]+=1
            pages+=1
            cursor=page["next_cursor"]
            if not cursor:break
        assert len(observed)==760
        cursor=None
        while True:
            args={"limit":25,"concepts":["Demo measure I","Demo measure J"]}
            if cursor:args["cursor"]=cursor
            page=await call(client,"get_record_series",**args)
            assert page["eligible"]==190
            for x in page["items"]:
                assert x["assertion_id"] not in observed
                observed.add(x["assertion_id"])
                roles[x["date_status"]]+=1
            pages+=1
            cursor=page["next_cursor"]
            if not cursor:break
        assert observed==grants and roles=={"included":900,"undated":50}
        times["walk_with_startup"]=perf_counter()-t
        print("Checked all approved row bindings",flush=True)
        old=await call(client,"get_record_series",concepts=["Demo measure C"],limit=3)
        old_cursor=old["next_cursor"]
        with p.state(write=True) as s:
            target=s["assertions"][22]
            review_assertion(p,s,target,decision="hold",reviewer="Synthetic",confirmed=set(),checked_original=True)
        refused=await client.call_tool("get_record_series",arguments={"concepts":["Demo measure C"],"cursor":old_cursor})
        assert refused.is_error
    with p.state() as s:
        assert timed("revised_release",lambda:publish(p,s,db))["approved"]==949
    async with stdio_client(server(p,config)) as streams, ClientSession(*streams) as client:
        await client.initialize()
        index=await call(client,"get_history_map")
        assert index["findings_in_view"]==949
        assert (await call(client,"get_record_series",concepts=["Demo measure C"]))["eligible"]==94
        refused=await client.call_tool("get_record_series",arguments={"concepts":["Demo measure C"],"cursor":old_cursor})
        assert refused.is_error
    print(json.dumps(dict(originals=1000,reviewed=950,distinct_walked=len(observed),roles=roles,pages=pages,
        withheld_after_update=51,remaining=949,replay_inserts=0,stale_cursor_rejected=True,restored=True,
        seconds=times,total_elapsed=perf_counter()-start),sort_keys=True),flush=True)


if __name__=="__main__":
    if not __debug__:raise SystemExit("Use Python assertions.")
    asyncio.run(exercise(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3])))
