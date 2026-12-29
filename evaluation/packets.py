"""Rebuild synthetic request bodies. This file does not submit them."""
import argparse
import json
from pathlib import Path
from generate import generate
from reader import jobs, encode

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=["dev","test"])
    parser.add_argument("output",type=Path)
    parser.add_argument("--rankings",type=Path)
    args=parser.parse_args()
    source=args.rankings or Path(__file__).parent/"data"/(args.split+"-retrieval.jsonl")
    cases,_=generate()
    chosen=[c for c in cases if c["split"]==args.split]
    items=jobs(chosen,list(map(json.loads,source.read_bytes().splitlines())))
    with args.output.open("xb") as f:
        for item in items:f.write(encode(item)+b"\n")
    print(len(items),"synthetic packets generated locally. No requests sent.")
