"""Operator smoke test on a NEW synthetic profile/DB. Requires both scoped roles."""
import asyncio
import json
import os
from pathlib import Path
import re
import sys
from decimal import Decimal
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from medrag.builder_profile import (Profile, add_document, identity_decision, make_draft,
                                    review_assertion, review_fields, BuilderError, write_json)
from medrag.builder_release import publish, backup, restore, release_payload

DRAW="2024-03-02 08:15"
LABS=[("Total cholesterol","185","mg/dL"),("HDL cholesterol","45","mg/dL"),
      ("Serum iron","61","ug/dL"),("Total iron binding capacity","305","ug/dL"),
      ("AST","24","U/L"),("ALT","36","U/L"),("Platelet count","200","10^9/L")]


def fill(p):
    lines = [f"{name} {amount} {unit}" for name,amount,unit in LABS]
    text="FICTIONAL QUALITY CHECK FICT-601\nCollected "+DRAW+"\n"+"\n".join(lines)
    with p.state(write=True) as state:
        doc,_=add_document(p,state,"fictional-collection.txt",text.encode())
        page=doc["pages"][0]
        identity_decision(p,doc,page,decision="patient",reviewer="Fixture",basis="Fictional test only",checked_original=True)
        for item,line in zip(LABS,lines):
            name,amount,unit=item
            entry=make_draft(state,doc,page,concept=name,kind="lab_result",status="reported",
                excerpt=line,raw_value=amount,raw_unit=unit,raw_date=DRAW[:10],collection_time=DRAW,accession="FICT-601")
            review_assertion(p,state,entry,decision="approve",reviewer="Fixture",
                confirmed=set(review_fields(entry["revisions"][-1])),checked_original=True)


async def run(folder, db):
    if not re.fullmatch("mmb_check_[a-z0-9]{1,12}",db):
        raise ValueError("Use a dedicated mmb_check_ database and a new absolute destination.")
    if not folder.is_absolute() or folder.exists():raise ValueError("New absolute destination required")
    folder.mkdir(mode=0o700)
    p=Profile.create(folder/"profile","Fictional checks",fictional=True)
    fill(p)
    with p.state() as s:
        a=publish(p,s,db)
        assert not any(publish(p,s,db)["inserted"].values())
        assert backup(p,s,folder/"test.zip")["verified"]
        original=release_payload(p,s)
    assert restore(folder/"test.zip",folder/"restored")["restored"]
    p2=Profile(folder/"restored")
    with p2.state() as s:assert release_payload(p2,s)==original
    # A different profile must not bind to these rows.
    second=Profile.create(folder/"unrelated","Separate fictional profile",fictional=True)
    fill(second)
    try:
        with second.state() as s:publish(second,s,db)
    except BuilderError as exc:
        assert "another profile" in str(exc)
    else:raise AssertionError("Cross-profile acceptance")
    (p.root/"mcp").mkdir(mode=0o700,exist_ok=True)
    write_json(p.root/"mcp"/"metric-context.json",{"schema":"medical-metric-context-v1","release_id":a["release_id"],
        "date_of_birth":"1983-04-22","basis":"family_confirmed_canonical_identity"})
    child=StdioServerParameters(command=sys.executable,
        args=["-I","-B","-m","medrag.builder","--profile",str(p.root),"serve"],
        env={"MEDRAG_READ_DATABASE_URL":os.environ["MEDRAG_READ_DATABASE_URL"]})
    async with stdio_client(child) as streams, ClientSession(*streams) as session:
        await session.initialize()
        for name,expected in [("non_hdl_cholesterol",185-45),("transferrin_saturation",61*100//305),
                              ("fib4",40*24/(200*6))]:
            res=await session.call_tool("calculate_clinical_metric",arguments={"metric":name})
            assert not res.is_error
            obj=json.loads(res.content[0].text)
            assert len(obj["results"])==1,(name,obj.get("withheld"),obj.get("coverage"))
            record=obj["results"][0]
            assert Decimal(record["calculated_value"])==Decimal(str(expected))
            assert all(i["verification_basis"]=="original_bytes_hash_verified" for i in record["inputs"])
            assert "1983-04-22" not in str(obj)
            print(name,record["calculated_value"],record["unit"])
        # Withhold one input and require immediate revocation, even in an open session.
        with p.state(write=True) as s:
            review_assertion(p,s,s["assertions"][0],decision="hold",reviewer="Fixture",confirmed=set(),checked_original=True)
        check=await session.call_tool("get_history_overview",arguments={})
        assert check.is_error or json.loads(check.content[0].text)["approved_coverage"]["reanchored_findings"]==0
    with p.state() as s:
        assert publish(p,s,db)["approved"]==6
    print("Publication replay, fresh-profile restore, isolation and revocation passed.")


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions.")
    asyncio.run(run(Path(sys.argv[1]),sys.argv[2]))
