"""Deterministic series and reference-event queries over a single reviewed snapshot.

These utilities consume only the bounded, re-anchored projection. They cannot
query the raw intake tables. They do not infer a time, episode or attribution.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import json
import re
import unicodedata

from .retrieval import _cursor_scope, _decode_cursor, _encode_cursor
from .whole_history_overview import scope_evidence, evidence_ref

ITEM_BUDGET = 30000


def key(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def phrase(text, term):
    return bool(re.search(r"(?<!\w)"+re.escape(key(term))+r"(?!\w)", key(text)))


def clinical_day(scoped):
    when = scoped["date"]
    if (scoped["status"]=="included" and scoped["date_basis"]=="clinical" and
        when["role"] not in {"report","historical"} and when["precision"]=="day"
        and when["start_date"]==when["end_date"]):
        return when["start_date"]
    return None


def item(row,scoped,include_text=True):
    result = {**evidence_ref(row), "date":scoped["date"], "date_status":scoped["status"],
              "date_basis":scoped["date_basis"],"recorded_status":row.get("status"),
              "concept":row["concept"],"kind":row["kind"], "evidence_data_only":True}
    for k in ("raw_value","raw_unit","operator","field_confidence","verification"):
        if row.get(k) is not None:result[k]=row[k]
    if include_text:result["excerpt"]=row["excerpt"]
    return result


def paginate(rows, snapshot, name, params, limit, cursor):
    if type(limit) is not int or not 1<=limit<=40:
        raise ValueError("Invalid page size.")
    signature=_cursor_scope("sequence-v1",snapshot.snapshot_id,name,params)
    marker=_decode_cursor(cursor,signature,(int,))
    i=marker[0] if marker else 0
    if marker and not 0<i<len(rows):
        raise ValueError("Invalid continuation.")
    used=0
    page=[]
    for r in rows[i:i+limit]:
        used+=1+len(json.dumps(r,ensure_ascii=False,allow_nan=False).encode())
        if used>ITEM_BUDGET:
            if not page:raise ValueError("Narrow the query.")
            break
        page.append(r)
    end=i+len(page)
    return {"items":page,"offset":i,"returned":len(page),"eligible":len(rows),
            "more":end<len(rows),"next_cursor":_encode_cursor(signature,(end,)) if end<len(rows) else None}


def scoped_rows(snapshot, *, date_from=None,date_to=None,as_of=None):
    window=dict(date_from=date_from,date_to=date_to,as_of=as_of)
    scope_evidence({},**window)
    filtered=Counter()
    rows=[]
    for r in snapshot.rows:
        sc=scope_evidence(r,**window)
        d=sc["date"]
        if sc["status"]=="included":
            if (date_from and d["start_date"]<date_from) or (date_to and d["end_date"]>date_to):
                filtered["partial_overlap"]+=1
                continue
        elif any(window.values()) or sc["status"] not in ("undated","date_conflict"):
            filtered[sc["status"]]+=1
            continue
        rows.append((r,sc))
    return rows,dict(filtered)


def compatible(row,sc,params):
    if params.get("concepts") and key(row["concept"]) not in {key(t) for t in params["concepts"]}:
        return "different_label"
    if params.get("date_role") and (sc["date"] or {}).get("role")!=params["date_role"]:
        return "different_role"
    if params.get("unit") and (row.get("raw_unit") or "").strip()!=params["unit"].strip():
        return "different_unit"
    if params.get("statuses") and key(row.get("status")) not in {key(t) for t in params["statuses"]}:
        return "different_status"
    if not all(phrase(row["excerpt"],t) for t in params.get("require_terms",[])):
        return "literal_missing"
    if any(phrase(row["excerpt"],t) for t in params.get("exclude_terms",[])):
        return "excluded_literal"
    return None


def order(pair):
    row,s=pair
    d=s["date"] or {}
    return (d.get("start_date","9999-12-31"),d.get("end_date","9999-12-31"),row["assertion_id"])


def overview_index(snapshot,limit=16,cursor=None,**window):
    pairs,filtered=scoped_rows(snapshot,**window)
    buckets=defaultdict(list)
    for r,s in pairs:buckets[r["concept"]].append((r,s))
    entries=[]
    for label,group in sorted(buckets.items(),key=lambda x:(key(x[0]),x[0] or "")):
        dated=[clinical_day(s) for _,s in group if clinical_day(s)]
        units=sorted({r["raw_unit"] for r,_ in group if r.get("raw_unit")})
        entries.append({"concept":label,"findings":len(group),
                        "source_positions":len({r["source_id"] for r,_ in group}),
                        "clinical_days":len(set(dated)), "first_clinical_day":min(dated,default=None),
                        "last_clinical_day":max(dated,default=None),
                        "other_date_basis_or_uncertain":len(group)-len(dated),
                        "units":units[:5],"units_omitted":max(0,len(units)-5)})
    return {**paginate(entries,snapshot,"index",window,limit,cursor),"time_exclusions":filtered,
            "findings_in_view":len(pairs),"counts_are":"approved findings, not independent events",
            "next":"Use exact labels in get_record_series. Inspect each date role and all pages."}


def series(snapshot,limit=10,cursor=None,include_text=True,**params):
    view,filtered=scoped_rows(snapshot,**{k:params.get(k) for k in ("date_from","date_to","as_of")})
    matches=[]
    excluded=Counter()
    for r,s in sorted(view,key=order):
        reason=compatible(r,s,params)
        if reason:excluded[reason]+=1
        else:matches.append(item(r,s,include_text))
    counts=Counter((r["date"] or {}).get("role",r["date_status"]) for r in matches)
    return {**paginate(matches,snapshot,"series",dict(params,include_text=include_text),limit,cursor),
            "time_exclusions":filtered,"other_exclusions":dict(excluded),"date_roles":dict(counts),
            "limits":"Literal filters may miss paraphrases. Counts describe findings and include possible duplicate events. Inspect every page before concluding."}


def neighbors(snapshot,anchor_id,limit=10,cursor=None,days_each_side=1,include_text=True,**params):
    cutoff=params.get("as_of")
    view,filtered=scoped_rows(snapshot,as_of=cutoff)
    match=next(((r,s) for r,s in view if r["assertion_id"]==anchor_id),None)
    if match is None:raise LookupError("Anchor unavailable in this scope.")
    anchor,sc=match
    day=clinical_day(sc)
    if not day or (sc["date"]["role"],day,day) not in snapshot.literal_dates.get(anchor_id,()):
        raise ValueError("Use a precise, reviewed clinical day as anchor.")
    groups=defaultdict(list)
    excluded=Counter()
    for row,s in sorted(view,key=order):
        if row["assertion_id"]==anchor_id:continue
        reason=compatible(row,s,params)
        target=clinical_day(s)
        if not reason and (not target or (s["date"]["role"],target,target) not in snapshot.literal_dates.get(row["assertion_id"],())):
            reason="no_exact_nonhistorical_clinical_day"
        if reason:
            excluded[reason]+=1
            continue
        distance=(date.fromisoformat(target)-date.fromisoformat(day)).days
        groups[distance].append(item(row,s,include_text))
    offsets=sorted(groups)
    earlier=[d for d in offsets if d<0]
    later=[d for d in offsets if d>0]
    selected=earlier[-days_each_side:]+([0] if 0 in groups else [])+later[:days_each_side]
    items=[{**r,"days_from_anchor":d,"side":"before" if d<0 else "after" if d>0 else "same_day",
            "same_day_matches":len(groups[d])} for d in selected for r in groups[d]]
    return {**paginate(items,snapshot,"neighbors",[anchor_id,days_each_side,include_text,params],limit,cursor),
            "anchor":item(anchor,sc,include_text),"time_exclusions":filtered,"other_exclusions":dict(excluded),
            "distinct_days_before":len(earlier),"distinct_days_after":len(later),
            "nearest_before_days":-earlier[-1] if earlier else None,"nearest_after_days":later[0] if later else None,
            "limits":"All ties on selected days are retained across pages. Same-day ordering, treatment effect, identity of an episode and clinical comparability are not established. Repeat with separate filters for each requested concept."}
