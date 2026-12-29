"""Resolve search wording against the currently approved clinical labels."""

from collections import Counter
import re

from .measurements import clinical_search_aliases, measurement_aliases, sleep_index_phase
from .whole_history_overview import _FOCUS_ALIASES, _text_words, evidence_ref, topic_for


_STOP = frozenset(
    "a about after all am an and any are at before by can could did do does for from had has have how i in is it me "
    "my of on or our please report results she show so tell that the their there this to was were what when where "
    "which with would you range levels values history".split()
)
_BROAD_PHRASES = (
    "unresolved issues", "next appointment", "appointment preparation", "whole history", "full history",
    "overall", "open issues", "missing evidence", "missing records", "what matters", "get up to speed",
)
_PAP = frozenset({"pap", "cpap", "apap", "bipap"})
_USAGE = frozenset({"use", "used", "usage", "adherence", "compliance", "hours"})
_MEDICATION = frozenset({"medication", "medication_use", "treatment", "adverse_reaction"})
_MEASUREMENT_KINDS = frozenset({"lab_result", "lab_panel", "measurement"})
_RANK = {
    "exact_record_label": 0,
    "equivalent_measurement_label": 1,
    "catalog_alias": 2,
    "clinical_search_hint": 3,
    "token_overlap": 4,
}


def _phrase(value, phrase):
    return f" {phrase} " in f" {value} "


def _pap_use(normalized, terms):
    return bool(
        (terms & _PAP or _phrase(normalized, "positive airway pressure"))
        and terms & _USAGE
    )


def _search_hint(query, wanted, concept, words, kind):
    if _phrase(query, "iron stores") and concept in _FERRITIN_LABELS:
        return ["iron stores"]
    if _pap_use(query, wanted):
        if kind not in _MEDICATION and _pap_use(concept, words) and not (
            sleep_index_phase(concept) or "ahi" in words
            or "index" in words and bool(words & {"apnea", "apnoea", "hypopnea", "hypopnoea"})
        ):
            return ["PAP device use"]
        return []
    if _phrase(query, "back pressure") or "backpressure" in wanted:
        side = wanted & {"left", "right", "bilateral"}
        if (not side or side & words) and words & {"hydronephrosis", "hydroureteronephrosis"}:
            return ["back pressure"]
    if wanted & {"stone", "stones"} and words & {"calculus", "calculi", "stone", "stones"}:
        side = wanted & {"left", "right", "bilateral"}
        if side and not side & words:
            return []
        if words & {"renal", "kidney", "ureter", "ureteric", "ureteral", "calyx"}:
            return sorted((side & words) | (wanted & {"stone", "stones"}))
    return []


_FERRITIN_LABELS = {_text_words(label) for label in measurement_aliases(("ferritin",))}


def _match(query, wanted, label, concept, kind, equivalent, aliases, phases):
    only_pap_use = _pap_use(query, wanted) and not (wanted & {"ahi", "apnea", "apnoea", "index"})
    if concept == query and not (only_pap_use and kind in _MEDICATION):
        return "exact_record_label", sorted(wanted)
    words = set(concept.split()) - _STOP
    side = wanted & {"left", "right", "bilateral"}
    label_side = words & {"left", "right", "bilateral"}
    if side and label_side and not side & label_side:
        return None
    hint = _search_hint(query, wanted, concept, words, kind)
    if only_pap_use:
        return ("clinical_search_hint", hint) if hint else None
    if concept in equivalent:
        return "equivalent_measurement_label", sorted(wanted)
    phase = sleep_index_phase(label)
    # The general AHI lookup intentionally discovers multiple measurement phases.
    if concept in aliases and not (phase and phases and phase != phases):
        return "catalog_alias", sorted(wanted)
    if hint or phase and phases == "unspecified":
        return "clinical_search_hint", hint or ["AHI phase"]
    overlaps = wanted & words
    return ("token_overlap", sorted(overlaps)) if overlaps else None


def _lookup(concept, kinds):
    if kinds and kinds <= _MEASUREMENT_KINDS:
        return {"tool": "get_measurements", "arguments": {"concept": concept}}
    return {"tool": "get_timeline", "arguments": {"concepts": [concept]}}


def resolve_concepts(snapshot, query, *, limit=8, aliases=()):
    """Suggest recorded canonical labels without inferring a clinical finding."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("Supply a concept result limit between 1 and 20.")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 400:
        raise ValueError("Supply a bounded concept lookup phrase.")
    normalized = _text_words(query)
    if not normalized:
        raise ValueError("Supply a searchable concept lookup phrase.")
    wanted = set(normalized.split()) - _STOP
    broad = any(_phrase(normalized, phrase) for phrase in _BROAD_PHRASES)
    approved = {}
    topics = Counter()
    for row in snapshot.rows:
        label = row.get("concept")
        if not isinstance(label, str) or not label.strip():
            continue
        topics[topic_for(row)] += 1
        approved.setdefault(label, []).append(row)

    equivalent = {_text_words(term) for term in measurement_aliases((query,))}
    phase = sleep_index_phase(query)
    if phase and phase != "unspecified":
        equivalent.update(_text_words(term) for term in clinical_search_aliases(query))
    alias_keys = {_text_words(alias) for alias in aliases if isinstance(alias, str)}
    candidates = []
    for label, rows in approved.items():
        concept = _text_words(label)
        kinds = {row.get("kind") for row in rows}
        kind_for_hint = "medication" if kinds and kinds <= _MEDICATION else ""
        item = _match(normalized, wanted, label, concept, kind_for_hint, equivalent, alias_keys, phase)
        if item is None or broad and item[0] == "token_overlap" and len(item[1]) < 2:
            continue
        match_type, matched_terms = item
        example = min(rows, key=lambda row: str(row.get("assertion_id") or ""))
        result = {"concept": label, "match_type": match_type, "matched_terms": matched_terms,
                  "approved_findings": len(rows), "example_evidence": evidence_ref(example),
                  "next_lookup": _lookup(label, kinds)}
        score = (_RANK[match_type], -len(matched_terms), len(concept.split()), label.casefold(), label)
        candidates.append((score, result))
    candidates.sort(key=lambda pair: pair[0])
    items = [item for _, item in candidates[:limit]]
    topic_hints = {topic for topic in topics if _phrase(normalized, _text_words(topic))}
    topic_hints.update(topic for name, topic in _FOCUS_ALIASES.items()
                       if topic in topics and _phrase(normalized, name))
    if _phrase(normalized, "iron stores") and "hematology_iron" in topics:
        topic_hints.add("hematology_iron")
    if _pap_use(normalized, wanted) and "sleep_respiratory_ent" in topics:
        topic_hints.add("sleep_respiratory_ent")
    suggested_calls = []
    if broad or not items and not topic_hints:
        suggested_calls.append({"tool": "get_history_overview", "arguments": {},
                                "reason": "Start a broad review without an exact focus filter."})
    if broad and any(word in normalized.split() for word in ("unresolved", "appointment", "open")):
        suggested_calls.append({"tool": "get_followups", "arguments": {},
                                "reason": "Review documented follow-up needs across topics."})
    result_topics = [{"focus": focus, "approved_findings": topics[focus]} for focus in sorted(topic_hints)]
    return {
        "items": items,
        "topic_suggestions": result_topics,
        "suggested_calls": suggested_calls,
        "coverage": {"approved_findings_examined": len(snapshot.rows), "approved_labels_examined": len(approved),
                     "candidate_labels": len(candidates)},
        "truncated": len(candidates) > limit,
        "interpretation": "Suggestions are approved record labels for retrieval. A search hint or token match alone "
                          "cannot establish clinical equivalence, a diagnosis, or an event.",
    }
