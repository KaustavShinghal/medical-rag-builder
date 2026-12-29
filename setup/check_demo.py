"""Exercise the installed stdio tools against *only* the built-in fictional demo."""
import asyncio
import json
import os
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from medrag.builder_profile import Profile

async def check(path, reader_file=None):
    profile = Profile(path)
    with profile.state() as state:
        assert state["fictional"] and len(state["documents"])==2
        assert state["label"]=="Alex Synthetic (FICTIONAL DEMO)"
    child = StdioServerParameters(command=sys.executable,
        args=["-I","-B","-m","medrag.builder","--profile",str(path),"serve"],
        env={} if reader_file else {"MEDRAG_READ_DATABASE_URL":os.environ["MEDRAG_READ_DATABASE_URL"]})
    if reader_file:
        child=StdioServerParameters(command=sys.executable,args=["-I","-B",str(Path(__file__).with_name("reader.py")),
                                    str(path),str(reader_file)],env={})
    async with stdio_client(child) as streams, ClientSession(*streams) as session:
        await session.initialize()
        tools=(await session.list_tools()).tools
        assert len(tools)==29
        for t in tools:
            assert t.description and t.annotations.read_only_hint and not t.annotations.destructive_hint and not t.annotations.open_world_hint
        concept = "sample marker"
        aid = "demo-sample-marker"
        sid = "demo-synthetic-lab-20260410"
        q={"query":concept}
        c={"concept":concept}
        e={"assertion_id":aid}
        claim=dict(c,raw_value="42", raw_unit="fictional units",date_role="specimen",date="2026-04-10")
        full=dict(claim,assertion_ids=[aid],expected_status="reported")
        examples={
          "find_evidence_set":{"question":"Which sample marker was collected?"}, "get_history_map":{},
          "get_record_series":{"concepts":[concept]}, "get_event_neighbors":{"anchor_id":aid,"concepts":[concept]},
          "search_history":q, "resolve_concepts":q, "get_measurements":c, "get_episode":dict(q,concepts=[concept]),
          "get_evidence":e,"check_claim":claim,"trace_followup":e,"search_related":e,"find_source_leads":q,
          "get_question_context":{"question":"What is the sample marker?"},
          "investigate_history":{"question":"What is the sample marker?"},
          "audit_finding":dict(claim,assertion_ids=[aid]),"run_analysis":c,
          "compare_periods":{"concepts":[concept],"first_period":{"start":"2026-01-01","end":"2026-06-30"},
                             "second_period":{"start":"2026-07-01","end":"2026-12-31"}},
          "get_paired_measurements":{"concepts":[concept,"unrecorded marker"]},
          "calculate_clinical_metric":{"metric":"non_hdl_cholesterol"},
          "compare_imaging_reports":{"first_source_id":sid,"second_source_id":"demo-synthetic-comparison-20260918"},
          "review_clinical_claims":{"claims":[full,dict(full,date="2026-09-18"),dict(full,raw_value="43"),
                                     dict(full,raw_unit="other units"),dict(full,date_role="report"),
                                     dict(full,expected_status="negated")]}}
        errors=[]
        for t in tools:
            res=await session.call_tool(t.name,arguments=examples.get(t.name,{}))
            if res.is_error:
                errors.append(t.name)
                continue
            obj=json.loads(res.content[0].text)
            assert "condition suspected" not in str(obj) and "No new sample recorded" not in str(obj)
            if t.name=="get_tool_guide":assert len(obj["workflows"])==16
            if t.name=="review_clinical_claims":
                print("Gate:",[a["status"] for a in obj["checks"]])
                assert [a["status"] for a in obj["checks"]]==["verified"]+["withheld"]*5
            if t.name in {"get_record_series","find_evidence_set"}:
                assert obj["eligible"]==1 and obj["items"][0]["assertion_id"]==aid
            if t.name=="get_event_neighbors":
                assert obj["anchor"]["assertion_id"]==aid and not obj["items"]
            if t.name=="get_history_map":assert obj["items"][0]["concept"]==concept
            if t.name=="get_evidence":assert obj["item"]["source_id"]==sid
            if t.name=="search_history":
                print("Search:",obj.get("search_modes"),obj.get("authorized_vector_hits"))
                if "vector" in obj["search_modes"]:assert obj["authorized_vector_hits"]
                assert aid in str(obj)
        held=await session.call_tool("get_evidence",arguments={"assertion_id":"demo-unreviewed-interpretation"})
        assert held.is_error
        print("Discovered and invoked",len(tools),"tools. Bounded errors:",errors)
        assert errors==["compare_imaging_reports"]

if __name__=="__main__":
    if not __debug__:raise SystemExit("Run with assertions enabled.")
    asyncio.run(check(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve() if len(sys.argv)==3 else None))
