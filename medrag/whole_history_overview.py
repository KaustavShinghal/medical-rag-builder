"""Compact chronology derived from a complete, already approved evidence snapshot."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import re
from typing import Iterable, Mapping


DATE_PRIORITY = ("event", "specimen", "consultation", "result", "start", "stop")
SCOPE_STATES = ("included", "undated", "date_conflict", "outside_window", "after_as_of",
                "availability_unknown", "overlaps_as_of", "outside_focus")
LINK_TYPES = frozenset({"duplicate_representation", "reviewed_continuation", "same_test_support", "followup_context"})
MAX_YEARS, MAX_MILESTONES, MAX_LINKS, MAX_COMPARISON_CANDIDATES = 40, 12, 12, 10
_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_EXACT_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)\Z")
_WORDS = re.compile(r"[a-z0-9]+")
_CONTEXT = ("method", "specimen", "site", "laterality", "modality", "device")
_TOPIC_PATTERNS = tuple((topic, re.compile(pattern)) for topic, pattern in (
    ("glycemic_metabolic", r"\b(?:a1c|hba1c|glucose|glycated h(?:a)?emoglobin|blood sugar|insulin|homa|diabet\w*)\b"),
    ("cardiovascular_lipids", r"\b(?:cardi\w*|holter|ecg|ekg|echo(?:cardi\w*)?|blood pressure|heart|lipid\w*|cholesterol|triglycerid\w*|hdl|ldl|apolipoprotein\w*)\b"),
    ("hematology_iron", r"\b(?:ferritin|iron|transferrin|tibc|hemoglob\w*|haemoglob\w*|count|hematocrit|haematocrit|platelet\w*|mcv|mch|mchc|rdw|an(?:a)?emia|leukocyt\w*|rbc|wbc)\b"),
    ("renal_urinary", r"\b(?:ureter\w*|hydronephros\w*|urinar\w*|urin\w*|kidney\w*|renal|egfr|creatinin\w*|urea)\b"),
    ("sleep_respiratory_ent", r"\b(?:sleep|apn(?:o)?ea|ahi|osas?|cpap|pap|sept\w*|sinus\w*|nasal|respirator\w*|pulmonar\w*|spirometr\w*)\b"),
    ("reproductive_pelvic", r"\b(?:uter\w*|ovari\w*|endometr\w*|fibroid\w*|gyn\w*|myomectom\w*|hysterectom\w*|hysteroscop\w*|pelvi\w*|menstr\w*|estradiol|prolactin)\b"),
    ("musculoskeletal_bone", r"\b(?:spine|vertebr\w*|lumbar|cervical spine|dexa|dxa|bone|osteopor\w*|osteopen\w*|fractur\w*|arthr\w*|femoral neck|vitamin d)\b"),
    ("thyroid_nutrition", r"\b(?:thyroid\w*|tsh|thyro\w*|free t[34]|vitamin\w*|b12|folat\w*|parathy\w*|nutrition\w*)\b"),
    ("digestive_hepatic", r"\b(?:gastro\w*|bowel|colon\w*|liver|hepat\w*|stomach|gallbladder|bilirubin|transaminas\w*|alkaline phosphatase|sgot|sgpt|ggt|pancrea\w*)\b"),
    ("neurologic_mental", r"\b(?:neurol\w*|migraine\w*|brain|seizur\w*|memory|depression|anxiety|cogniti\w*)\b"),
    ("immune_infectious", r"\b(?:immun\w*|infect\w*|allerg\w*|antibod\w*|antinuclear|autoimmun\w*|crp|sedimentation rate|esr)\b"),
))
_PHASE_PRIORITY = {
    "adverse_reaction": 10, "performed_procedure": 9, "confirmed_exposure": 8, "diagnosis": 7,
    "observed_outcome": 6, "explicit_absence": 5, "reported_exposure": 4, "recorded_procedure": 3,
    "planned_or_prescribed": 2, "recorded_finding": 1,
}
_FOCUS_ALIASES = {
    "iron markers": "hematology_iron", "blood counts": "hematology_iron", "anaemia": "hematology_iron",
    "anemia": "hematology_iron", "diabetes": "glycemic_metabolic", "blood sugar": "glycemic_metabolic",
    "heart health": "cardiovascular_lipids", "cardiology": "cardiovascular_lipids",
    "urology": "renal_urinary", "kidney function": "renal_urinary", "sleep medicine": "sleep_respiratory_ent",
    "sleep apnea": "sleep_respiratory_ent", "sleep apnoea": "sleep_respiratory_ent",
    "gynecology": "reproductive_pelvic", "gynaecology": "reproductive_pelvic",
    "bone health": "musculoskeletal_bone", "thyroid health": "thyroid_nutrition",
    "liver function": "digestive_hepatic", "neurology": "neurologic_mental",
}


def _text_words(value: str) -> str:
    return " ".join(_WORDS.findall(value.lower()))


def _iso_day(value) -> str | None:
    if type(value) is date:
        return value.isoformat()
    if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _date_bound(value) -> str | None:
    bound = _iso_day(value)
    if value is not None and bound is None:
        raise ValueError("History windows require valid ISO calendar dates.")
    return bound


def _interval(entry: Mapping) -> tuple[str, str] | None:
    start, end = _iso_day(entry.get("start_date")), _iso_day(entry.get("end_date"))
    return (start, end) if start and end and start <= end else None


def _role_date(entries: list[Mapping], role: str) -> tuple[dict | None, bool]:
    role_entries = [entry for entry in entries if entry.get("role") == role]
    intervals = {_interval(entry) for entry in role_entries}
    candidates = intervals - {None}
    if not candidates:
        return None, False
    if len(intervals) != 1:
        return None, True
    start, end = next(iter(candidates))
    precisions = {entry.get("precision") for entry in role_entries}
    return {"role": role, "start_date": start, "end_date": end,
            "precision": next(iter(precisions)) if len(precisions) == 1 else None}, False


def _primary_date(row: Mapping) -> tuple[dict | None, str]:
    entries = row.get("dates") or []
    if any(entry.get("role") == "historical" for entry in entries):
        historical, conflict = _role_date(entries, "historical")
        if historical is not None:
            return historical, "clinical"
        # In a comparison column the newer report date cannot date the old result.
        return None, "conflict" if conflict else "undated"
    for role in (*DATE_PRIORITY, "report"):
        interval, conflict = _role_date(entries, role)
        if conflict:
            return None, "conflict"
        if interval is not None:
            return interval, "report_only" if role == "report" else "clinical"
    return None, "undated"


def primary_date(row: Mapping) -> dict | None:
    """Return a recorded clinical interval, or a separately labelled report interval."""
    return _primary_date(row)[0]


def _availability(row: Mapping) -> str | None:
    recorded = _iso_day(row.get("_available_on"))
    reports = [entry for entry in row.get("dates") or [] if entry.get("role") == "report"]
    intervals = [_interval(entry) for entry in reports]
    if any(interval is None for interval in intervals):
        return None
    dates = [interval[1] for interval in intervals if interval is not None]
    if recorded is not None:
        dates.append(recorded)
    return max(dates, default=None)


def scope_evidence(row: Mapping, *, date_from=None, date_to=None, as_of=None) -> dict:
    """Classify one row without assuming an undated report was available at a cutoff."""
    start, end, cutoff = map(_date_bound, (date_from, date_to, as_of))
    if start and ((end and start > end) or (cutoff and start > cutoff)):
        raise ValueError("History window dates are reversed.")
    interval, basis = _primary_date(row)
    status = "included"
    availability = _availability(row) if cutoff else None
    if cutoff and availability and availability > cutoff:
        status = "after_as_of"
    elif interval is not None and cutoff and interval["start_date"] > cutoff:
        status = "after_as_of"
    elif interval is not None and ((start and interval["end_date"] < start)
                                   or (end and interval["start_date"] > end)):
        status = "outside_window"
    elif cutoff and interval is not None and interval["end_date"] > cutoff:
        status = "overlaps_as_of"
    elif cutoff and availability is None:
        status = "availability_unknown"
    elif interval is None:
        status = "date_conflict" if basis == "conflict" else "undated"
    return {"status": status, "date": interval, "date_basis": basis}


def evidence_ref(row: Mapping) -> dict:
    return {key: row.get(key) for key in ("assertion_id", "revision", "source_id", "reading_id", "page_number")}


def topic_for(row: Mapping) -> str:
    concept = _text_words(str(row.get("concept") or ""))
    for topic, pattern in _TOPIC_PATTERNS:
        if pattern.search(concept):
            return topic
    return "other_laboratory" if row.get("kind") in {"lab_result", "lab_panel"} else "other_clinical"


def care_phase(row: Mapping) -> str:
    kind = _text_words(str(row.get("kind") or "")).replace(" ", "_")
    status = _text_words(str(row.get("status") or "")).replace(" ", "_")
    if status in {"negated", "absent", "negative", "ruled_out", "explicit_absence", "not_present"}:
        return "explicit_absence"
    if kind == "recommendation" or status in {"recommended", "planned", "prescribed", "ordered", "proposed", "scheduled"}:
        return "planned_or_prescribed"
    if kind == "adverse_reaction":
        return "adverse_reaction"
    if kind == "procedure":
        return "performed_procedure" if status in {"performed", "completed", "undertaken", "done"} else "recorded_procedure"
    if kind in {"medication", "medication_use", "treatment"}:
        if status in {"administered", "actual_use", "taken", "confirmed_exposure", "used"}:
            return "confirmed_exposure"
        if status in {"reported_use", "reported_taking", "reported_taken"}:
            return "reported_exposure"
        return "medication_context"
    if status in {"resolved", "improved", "worsened", "unchanged", "follow_up_finding"}:
        return "observed_outcome"
    if kind == "diagnosis" and status in {"confirmed", "documented", "diagnosed", "present"}:
        return "diagnosis"
    return "recorded_finding"


def _focused(row: Mapping, topic: str, focus: str | None) -> bool:
    if focus is None:
        return True
    if _FOCUS_ALIASES.get(focus) == topic:
        return True
    candidates = (topic, str(row.get("concept") or ""), str(row.get("kind") or ""))
    return any(f" {focus} " in f" {_text_words(candidate)} " for candidate in candidates)


def _event_key(row: Mapping, interval: dict | None) -> tuple:
    key = row.get("_event_key")
    if key and interval:
        return ("recorded", key, interval["role"], interval["start_date"], interval["end_date"])
    return "assertion", row.get("assertion_id"), row.get("revision")


def _item(row: Mapping, interval: dict | None, phase: str) -> dict:
    return {"evidence": evidence_ref(row), "concept": row.get("concept"), "kind": row.get("kind"),
            "recorded_status": row.get("status"), "phase": phase, "date": interval,
            "raw_value": row.get("raw_value"), "raw_unit": row.get("raw_unit"), "operator": row.get("operator")}


def _approved_relationships(links: Iterable[Mapping], anchors: dict) -> dict:
    reviewed = set()
    for link in links:
        left, right, relation = link.get("source_id"), link.get("related_source_id"), link.get("relation")
        if left in anchors and right in anchors and left != right and relation in LINK_TYPES:
            reviewed.add((left, right, relation))
    ordered = sorted(reviewed)
    return {"total": len(ordered), "by_relation": dict(Counter(relation for _, _, relation in ordered)),
            "shown": [{"relation": relation, "source_evidence": anchors[left], "related_evidence": anchors[right]}
                      for left, right, relation in ordered[:MAX_LINKS]],
            "omitted_from_preview": max(0, len(ordered) - MAX_LINKS)}


def _comparison_candidates(dated: list) -> dict:
    groups = defaultdict(dict)
    for item, _topic, basis, event in dated:
        value, unit, interval = item["raw_value"], item["raw_unit"], item["date"]
        if (basis != "clinical" or not item["concept"] or item["kind"] not in {"lab_result", "observation", "finding"}
                or item["phase"] not in {"recorded_finding", "observed_outcome"}
                or item["operator"] not in {None, "", "="} or not isinstance(value, str) or not _EXACT_NUMBER.fullmatch(value)
                or not isinstance(unit, str) or not unit.strip()):
            continue
        context = tuple(sorted((item.get("comparison_context") or {}).items()))
        key = (item["concept"].strip().casefold(), unit.strip(), interval["role"], context)
        groups[key].setdefault(event, item)
    previews = []
    for key, events in groups.items():
        points = sorted(events.values(), key=lambda item: item["date"]["start_date"])
        first, last = points[0], points[-1]
        if first["date"]["end_date"] >= last["date"]["start_date"]:
            continue
        previews.append({"concept": first["concept"], "date_role": key[2], "printed_unit": key[1],
                         "recorded_context": dict(key[3]), "dated_observation_groups": len(points),
                         "first": {"evidence": first["evidence"], "date": first["date"], "raw_value": first["raw_value"]},
                         "last": {"evidence": last["evidence"], "date": last["date"], "raw_value": last["raw_value"]}})
    previews.sort(key=lambda item: (-item["dated_observation_groups"], item["concept"].casefold(), item["date_role"]))
    return {"items": previews[:MAX_COMPARISON_CANDIDATES], "total": len(previews),
            "status": "candidate observation series for a separately validated comparison"}


def history_overview(rows: Iterable[Mapping], *, date_from=None, date_to=None, as_of=None,
                     focus=None, links: Iterable[Mapping] = ()) -> dict:
    """Summarise bounded evidence without returning a bulk export of the underlying records."""
    start, end, cutoff = map(_date_bound, (date_from, date_to, as_of))
    if start and ((end and start > end) or (cutoff and start > cutoff)):
        raise ValueError("History window dates are reversed.")
    if focus is not None and not isinstance(focus, str):
        raise ValueError("Use a topic name or concept for a focused history.")
    focus = _text_words(focus) if focus is not None else None
    if focus == "":
        raise ValueError("Use a nonempty topic or concept for a focused history.")
    counts = Counter(dict.fromkeys(SCOPE_STATES, 0))
    examined_sources = set()
    unplaced_reasons = Counter()
    topic_additions = defaultdict(Counter)
    chronology = defaultdict(list)
    dated, undated = [], []
    for row in rows:
        examined_sources.add(row.get("source_id"))
        topic = topic_for(row)
        eligibility = scope_evidence(row, date_from=start, date_to=end, as_of=cutoff)
        status, interval = eligibility["status"], eligibility["date"]
        if not _focused(row, topic, focus):
            status = "outside_focus"
        counts[status] += 1
        if status in {"included", "undated", "date_conflict"}:
            topic_additions[topic][status] += 1
        if status == "included":
            entry = _item(row, interval, care_phase(row))
            context = row.get("_clinical_context")
            if isinstance(context, Mapping):
                comparison_context = {key: context[key] for key in _CONTEXT if isinstance(context.get(key), str)
                                      and 0 < len(context[key]) <= 128}
                if comparison_context:
                    entry["comparison_context"] = comparison_context
            dated.append((entry, topic, eligibility["date_basis"], _event_key(row, interval)))
            chronology[interval["start_date"][:4]].append(dated[-1])
        elif status in {"undated", "date_conflict"}:
            reason = status
            if status == "undated" and any(entry.get("role") == "historical" for entry in row.get("dates") or []):
                reason = "historical_result_date_unresolved"
            unplaced_reasons[reason] += 1
            if not (start or end):
                undated.append({**_item(row, None, care_phase(row)), "reason": reason})

    dated.sort(key=lambda record: (record[0]["date"]["start_date"], record[0]["date"]["end_date"],
                                    str(record[0]["evidence"]["assertion_id"])))
    per_topic, anchors, phases = defaultdict(list), {}, Counter()
    for item, topic, _basis, event in dated:
        per_topic[topic].append((item, event))
        anchors.setdefault(item["evidence"]["source_id"], item["evidence"])
        phases[item["phase"]] += 1
    topics = []
    for topic, coverage in sorted(topic_additions.items()):
        entries = per_topic[topic]
        topics.append({"topic": topic, "coverage": dict(coverage), "clinical_events": len({event for _, event in entries}),
                       "earliest_evidence": entries[0][0] if entries else None,
                       "latest_evidence": entries[-1][0] if entries else None})
    year_keys = sorted(chronology)
    years = [{"year": int(year), "findings": len(chronology[year]),
              "clinical_events": len({event for _, _, _, event in chronology[year]}),
              "by_date_basis": dict(Counter(basis for _, _, basis, _ in chronology[year])),
              "by_topic": dict(Counter(topic for _, topic, _, _ in chronology[year]))}
             for year in year_keys[-MAX_YEARS:]]
    milestones = sorted(
        (record[0] for record in dated if record[0]["phase"] in _PHASE_PRIORITY),
        key=lambda item: (_PHASE_PRIORITY[item["phase"]], item["date"]["start_date"]), reverse=True,
    )
    undated.sort(key=lambda item: str(item["evidence"]["assertion_id"]))
    all_events = {event for _, _, _, event in dated}
    return {
        "window": {"date_from": start, "date_to": end, "as_of": cutoff, "focus": focus},
        "coverage": {"examined": sum(counts.values()), "examined_source_positions": len(examined_sources - {None}),
                     "accounted": dict(counts), "unplaced_date_reasons": dict(unplaced_reasons),
                     "included_source_positions": len(anchors), "clinical_events": len(all_events),
                     "recorded_event_groups": sum(group[0] == "recorded" for group in all_events),
                     "findings_without_combinable_event_key": sum(group[0] == "assertion" for group in all_events),
                     "dated_findings_by_basis": dict(Counter(r[2] for r in dated)),
                     "multi_year_intervals": sum(item["date"]["start_date"][:4] != item["date"]["end_date"][:4]
                                                 for item, _, _, _ in dated),
                     "covered_year_count": len(year_keys), "years_omitted_from_preview": len(year_keys) - len(years),
                     "event_basis": "recorded event keys with matching date role and interval, otherwise individual findings. "
                                    "These groups do not count visits or establish that a treatment took place.",
                     "year_basis": "recorded interval start year, with report-only dates counted separately"},
        "chronology": years, "topics": topics, "care_phases": dict(phases),
        "comparison_candidates": _comparison_candidates(dated),
        "milestones": {"items": milestones[:MAX_MILESTONES], "total_candidates": len(milestones),
                       "selection": "events and explicit outcome states, then other dated findings"},
        "unplaced_evidence": {"items": undated[:MAX_MILESTONES], "total_candidates": len(undated)},
        "reviewed_relationships": (_approved_relationships(links, anchors) if cutoff is None else
                                   {"status": "withheld_for_as_of", "shown": []}),
        "interpretation": "Coverage describes verified evidence in the supplied release. Sparse or absent records do not establish clinical absence.",
    }
