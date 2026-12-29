"""Walk an approved timeline via the reader-only stdio server, without ranking.

Writes only to stdout. Use on a local, protected terminal. This can disclose
every approved literal to that terminal. No request is sent to a language model.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def read_tool(client, name, arguments):
    reply=await client.call_tool(name,arguments=arguments)
    if reply.is_error:
        raise ValueError("Worker refused a request.")
    return json.loads(reply.content[0].text)


async def walk(client, *, limit=20, literals=False):
    seen=set()
    rows=[]
    start=await read_tool(client,"get_history_overview",{})
    release=start["release_id"]
    scope=start["approved_coverage"]
    total=scope["reanchored_findings"]
    if not 0<=total<=2000:raise ValueError("Unexpected coverage size.")
    cursor=None
    pages=0
    while True:
        params={"limit":limit}
        if cursor:params["cursor"]=cursor
        page=await read_tool(client,"get_timeline",params)
        pages+=1
        if (page["release_id"]!=release or page["coverage"]["eligible_for_pagination"]!=total
                or (not page["items"] and (cursor or total))):
            raise ValueError("Snapshot or denominator changed.")
        for row in page["items"]:
            aid=row["assertion_id"]
            if aid in seen or len(seen)>=total:raise ValueError("Duplicate or excess row.")
            seen.add(aid)
            if literals:
                reply=await read_tool(client,"get_evidence",{"assertion_id":aid})
                original=reply["item"]
                if reply["release_id"]!=release or any(
                    original[k]!=row[k] for k in ("assertion_id","revision","source_id","reading_id")
                ):raise ValueError("Evidence binding changed.")
                row["approved_excerpt"]=original["excerpt"]
            rows.append(row)
        cursor=page["next_cursor"]
        if not cursor:break
    end=await read_tool(client,"get_history_overview",{})
    if len(rows)!=total or end["release_id"]!=release or end["approved_coverage"]!=scope:
        raise ValueError("Inconsistent timeline coverage.")
    return {"release_id":release,"scope":"approved snapshot only","scope_check":scope,
            "pages":pages,"count":total,"items":rows,
            "limits":"This does not include the full operator archive or establish clinical completeness."}


async def main(args):
    child=StdioServerParameters(command=sys.executable,args=["-I","-B",str(Path(__file__).resolve().with_name("reader.py")),
        str(args.profile),str(args.reader_file)],env={})
    async with stdio_client(child) as streams, ClientSession(*streams) as session:
        await session.initialize()
        result=await walk(session,limit=args.limit,literals=args.with_excerpts)
    if not args.count_only:
        print(json.dumps(result,ensure_ascii=True,indent=2))
    else:
        print(json.dumps({k:v for k,v in result.items() if k not in ("items","release_id")},indent=2))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("profile",type=Path)
    ap.add_argument("reader_file",type=Path)
    ap.add_argument("--limit",type=int,default=20,choices=range(1,41))
    ap.add_argument("--with-excerpts",action="store_true")
    ap.add_argument("--count-only",action="store_true")
    ap.add_argument("--confirm-local-review",action="store_true",required=True)
    try:asyncio.run(main(ap.parse_args()))
    except Exception:
        print("Could not verify the complete approved timeline. Check the local reader and restart after any update.",file=sys.stderr)
        sys.exit(1)
