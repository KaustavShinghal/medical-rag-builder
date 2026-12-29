"""Curated measurement labels and directional clinical search aliases."""

_HEMOGLOBIN_LABELS = frozenset({
    "haemoglobin", "hemoglobin", "haemoglobin (hb)", "hemoglobin (hb)",
    "haemoglobin (hgb)", "hemoglobin (hgb)", "hb", "hgb",
})

_EQUIVALENT_LABELS = (
    frozenset({"hba1c", "hba1c (whole blood)", "glycated haemoglobin", "glycated hemoglobin"}),
    frozenset({"ferritin", "serum ferritin", "ferritin, serum"}),
    frozenset({"triglycerides", "triglyceride", "triglycerides, serum"}),
    _HEMOGLOBIN_LABELS,
)

_DASHES = "-‐‑‒–—−"
_SPACE_DASHES = str.maketrans(dict.fromkeys(_DASHES, " "))


def _key(term: str) -> str:
    return " ".join(term.casefold().translate(_SPACE_DASHES).split())


def _ahi_labels(templates, short_labels):
    words = (("apnea", "hypopnea"), ("apnoea", "hypopnoea"))
    return frozenset({*short_labels, *(
        template.format(index=f"{apnea}{separator}{hypopnea} index")
        for template in templates for apnea, hypopnea in words for separator in (" ", *_DASHES)
    )})


_SLEEP_INDEX_LABELS = {
    "unspecified": _ahi_labels(("{index}", "{index} (ahi)"), ("ahi", "sleep study ahi")),
    "diagnostic": _ahi_labels(("diagnostic portion {index}", "diagnostic {index}", "baseline {index}"),
                               ("diagnostic ahi", "diagnostic portion ahi", "baseline ahi")),
    "pap_titration": _ahi_labels(("{index} during pap titration", "pap titration {index}",
                                 "{index} during cpap titration", "cpap titration {index}"),
                                  ("pap titration ahi", "ahi during pap titration", "cpap titration ahi")),
    "pap_device": _ahi_labels(("pap device {index}", "pap device residual {index}",
                               "device reported {index}", "device-reported {index}"),
                                ("pap device ahi", "pap device residual ahi", "device reported ahi",
                                 "device-reported ahi")),
}
_PHASE_BY_LABEL = {_key(label): phase for phase, labels in _SLEEP_INDEX_LABELS.items() for label in labels}


def sleep_index_phase(label: str) -> str | None:
    """Identify the recorded AHI phase from a controlled label, if recognised."""
    return _PHASE_BY_LABEL.get(_key(label))


def clinical_search_aliases(term: str) -> set[str]:
    """Expand a requested clinical label while keeping qualified requests narrow."""
    if _key(term) in _HEMOGLOBIN_LABELS:
        return set(_HEMOGLOBIN_LABELS)
    phase = sleep_index_phase(term)
    if phase == "unspecified":
        # A broad AHI request discovers all phases. This does not make them
        # equivalent numerical measurements or contradictory observations.
        return set().union(*_SLEEP_INDEX_LABELS.values())
    return set(_SLEEP_INDEX_LABELS[phase]) if phase else set()


def measurement_aliases(terms):
    labels = {term.strip().lower() for term in terms}
    return {label for group in _EQUIVALENT_LABELS if group & labels for label in group}
