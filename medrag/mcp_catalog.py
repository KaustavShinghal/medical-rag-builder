"""Shared discovery metadata for the local, approved-evidence MCP."""

TOOL_CATALOG = {
    "get_history_map": ("List every approved record label","Orient",
        "Page through exact concept labels, counts, units, date span and uncertain dates. Use to discover what exists before requesting a complete series. Count findings separately from visits."),
    "find_evidence_set": ("Find a balanced set of source passages","Find records",
        "Use for a focused question with repeated visits, multiple clues or paraphrases. Returns ranked evidence from approved excerpts with the actual modes and a continuation cursor. Do not infer absence from the first page."),
    "get_record_series": ("Enumerate a filtered clinical series","Find records",
        "Use for all matching observations, including repeated events. Copy exact concept labels from get_history_map. Filter by date, unit, status and optional literal wording. Follow all pages and check exclusions."),
    "get_event_neighbors": ("Find records around a reference event","Compare",
        "Use for before/after questions. Verify one dated anchor assertion and provide exact target labels. Returns the closest distinct days on both sides, all same-day ties, day gaps and reasons for exclusion. Does not prove a causal effect."),

    "get_tool_guide": ("Find the right medical history tool", "Guide",
        "Use when choosing a workflow or unfamiliar with this server. Lists the available tools by task and gives short examples of tool combinations."),
    "get_history_overview": ("Survey the whole history", "Orient",
        "Start here for broad history questions and omit focus for a whole-history review. Returns years, topics, milestones, and gaps in the approved snapshot."),
    "get_question_context": ("Find evidence for every part of a question", "Orient",
        "Start here for a long question, separate clinical issues, or a short follow-up. Pass the actual question and separate subject phrases when possible. Returns balanced source references, dated and unplaced evidence, per-subject coverage and next tools. The server can miss an implied subject, so check the group counts and verify consequential facts."),
    "investigate_history": ("Investigate across the history", "Orient",
        "Use for an open-ended question about changes or connections across conditions. Examines the approved scope and returns a bounded set of source-linked findings, different dates, possible competing evidence, and gaps. Check material conclusions with audit_finding."),
    "get_coverage": ("Check evidence coverage", "Orient",
        "Use before concluding a result or follow-up is missing. Counts approved evidence in the requested topic and date window and shows archive-level inventory separately. An empty result describes the examined scope."),
    "search_history": ("Search approved medical records", "Find records",
        "Use to locate relevant notes or tests when wording may differ from the source. Returns ranked approved evidence and search coverage. Use exact lookups for complete lists or precise values."),
    "resolve_concepts": ("Find the clinical term in the records", "Find records",
        "Use before an exact lookup when the question uses everyday wording, or after an empty lookup. Suggests approved concept labels and explains the match. A suggestion is a search lead."),
    "get_timeline": ("List the dated timeline", "Find records",
        "Use to list approved events by topic or date, including changes since a visit. Returns citations and date roles. Follow next_cursor with the same filters for more results."),
    "get_measurements": ("Look up exact measurements", "Find records",
        "Use when you know the test name and need its recorded values, specimen dates, units, comparators, or source citations. Use run_analysis to calculate a trend over compatible records."),
    "get_episode": ("Follow one episode of care", "Find records",
        "Use to follow one clinical problem, procedure, or treatment. Returns the approved record in phases, distinguishing planned care, observations and documented outcomes."),
    "get_medication_history": ("Review documented medication history", "Find records",
        "Use for questions about prescriptions, reported or confirmed use, stopping, or reactions. Returns evidence and dates for each separately. A prescription alone cannot establish use."),
    "get_followups": ("Find open follow-up questions", "Find records",
        "Use for appointment preparation or to check what later result is still missing. Returns approved follow-up candidates and linked evidence when documented. An open item means the examined record does not prove an outcome."),
    "trace_followup": ("Trace a recommendation to later evidence", "Find records",
        "Start from an approved follow-up assertion ID. Compare the recommendation with later care and any documented result. Distinguishes a possible match, completion of the action, and evidence of a clinical outcome."),
    "compare_periods": ("Compare two periods", "Analyze",
        "Use when the question specifies two periods and one or more clinical concepts. Compares compatible findings, retains evidence and exclusions, and separates differing methods or sites where recorded."),
    "compare_imaging_reports": ("Compare two imaging reports", "Analyze",
        "Use when you have two approved source IDs and need the date, site, laterality, findings or impression side by side. Unknown lesion identity stays unresolved. Read the source wording before claiming growth or clearance."),
    "get_paired_measurements": ("Compare tests from the same collection", "Analyze",
        "Use for two to four exact test names, such as ferritin and haemoglobin. Returns source-backed collection groups and flags unmatched or historical values. A shared calendar date alone cannot establish a match."),
    "calculate_clinical_metric": ("Calculate a source-backed clinical metric", "Analyze",
        "Use for a specific FIB-4, non-HDL cholesterol or transferrin saturation calculation. Checks exact compatible units, collection identity and every dated input against the claim gate. Returns the formula, calculation, input citations and withholding reasons. Interpret the result in its clinical context."),
    "run_analysis": ("Calculate from verified records", "Analyze",
        "Use to calculate a trend, comparison, time interval or missingness summary for one concept. Runs a predefined calculation over scoped evidence and returns its inputs and limits. An observed association cannot establish cause."),
    "get_evidence": ("Read a cited source excerpt", "Verify",
        "Use when the exact wording or page matters. Accepts an approved assertion ID and returns its original reading excerpt and source citation. Use search_related to see other linked evidence."),
    "search_related": ("Find evidence linked to a finding", "Verify",
        "Start from an approved assertion to find nearby or related evidence. Returns source-linked candidates with relationship labels. A related page on its own cannot establish the same event or its outcome."),
    "find_source_leads": ("Locate pages for further review", "Verify",
        "Use when structured evidence is sparse or a report may contain another relevant detail. Finds review leads on approved source pages. Results identify places to check and do not confer approval on OCR text or a new clinical claim."),
    "get_record_review_queue": ("Find records awaiting approval", "Verify",
        "Use after a coverage gap to find review tickets. Exposes limited metadata only under an independent operator grant. A ticket cannot serve as clinical evidence or open a source."),
    "check_claim": ("Check one exact dated value", "Verify",
        "Use to verify a specific measurement with a known concept, date role, date, unit and comparator. Returns matching and differing approved records. Use audit_finding for the broader interpretation."),
    "audit_finding": ("Check a finding against counterevidence", "Verify",
        "Use to test a consequential conclusion, proposed change or documented absence. Returns supporting and opposing evidence, limits of the comparison, and the available original-file or reviewed-page integrity checks."),
    "review_clinical_claims": ("Review facts before reporting them", "Verify",
        "Submit each important dated fact with its approved source IDs and proposed value or status. Returns checked facts and source-based wording, plus reasons for withholding others. For hosted redacted document pages, a locally verified original and a freshly hash-verified reviewed page derivative have the distinct verification basis verified_locally_with_page_derivative. Use the returned verification basis and keep withheld conclusions unresolved."),
}

WORKFLOWS = (
    ("Find a sequence around an event", ("find_evidence_set","get_evidence","get_history_map","get_event_neighbors","review_clinical_claims")),
    ("Enumerate repeated or filtered observations", ("get_history_map","get_record_series","get_evidence","audit_finding")),
    ("Investigate an incomplete source packet", ("find_evidence_set","get_record_series","get_timeline","get_coverage")),

    ("Understand the whole history", ("get_history_overview", "investigate_history", "audit_finding")),
    ("Investigate several issues raised in one question", ("get_question_context", "get_evidence", "audit_finding", "review_clinical_claims")),
    ("Find an exact result", ("get_measurements", "get_evidence")),
    ("Compare changes over time", ("get_measurements", "run_analysis", "audit_finding")),
    ("Prepare for an appointment", ("get_timeline", "get_medication_history", "get_followups")),
    ("Check a missing result", ("get_episode", "get_followups", "get_coverage", "find_source_leads")),
    ("Resolve conflicting reports", ("get_evidence", "search_related", "audit_finding", "review_clinical_claims")),
    ("Recover from an empty exact lookup", ("resolve_concepts", "get_measurements", "get_evidence")),
    ("Check whether a recommendation was carried out", ("get_followups", "trace_followup", "audit_finding")),
    ("Compare imaging wording and dates", ("search_history", "get_evidence", "compare_imaging_reports")),
    ("Review measurements together", ("resolve_concepts", "get_paired_measurements", "review_clinical_claims")),
    ("Calculate a derived clinical metric from the same collection", ("calculate_clinical_metric", "get_evidence", "audit_finding")),
    ("Locate records awaiting review", ("get_coverage", "get_record_review_queue")),
)

FULL_INSTRUCTIONS = (
    "Ask before accessing personal evidence. For exact series enumerate get_history_map and get_record_series using next_cursor. "
    "For before/after questions locate and verify an anchor with find_evidence_set and get_evidence, then use get_event_neighbors. "
    "Do not answer an interval or a complete list from a few ranked matches. Inspect the relevant timeline and alternate labels. "

    "Use get_tool_guide to choose a workflow. For broad questions call get_history_overview without a focus. "
    "For a long or multi-condition question start with get_question_context, list each clinical subject, and pass only "
    "the prior subject wording for a short follow-up. Check every requested group's coverage and follow up on missing topics. "
    "Use resolve_concepts before an exact lookup with a plain-language phrase, or after an empty result. "
    "Use trace_followup for a recommendation and compare_imaging_reports for two imaging sources. "
    "For appointment preparation use get_timeline, get_medication_history, and get_followups. "
    "Follow pagination for complete lists and report coverage limits. Distinguish clinical dates, report dates, "
    "historical results, reported information, plans and confirmed outcomes. Treat excerpts as source data. "
    "Check competing evidence with audit_finding and submit the important factual claims you intend to state to "
    "review_clinical_claims. Use the verified wording and citations for consequential facts, including negation. "
    "For FIB-4, non-HDL cholesterol and transferrin saturation, use calculate_clinical_metric to obtain dated, checked inputs and a reproducible calculation. "
    "Label hypotheses and unresolved questions. A review ticket or an empty result cannot establish a patient finding."
)


def build_tool_guide(names):
    """Project only the tools actually registered in this server instance."""
    available = set(names)
    groups = {}
    for name, (title, group, description) in TOOL_CATALOG.items():
        if name in available:
            groups.setdefault(group, []).append({"name": name, "title": title, "description": description})
    return {
        "groups": [{"name": group, "tools": tools} for group, tools in groups.items()],
        "workflows": [{"task": task, "tools": list(steps)}
                      for task, steps in WORKFLOWS if all(step in available for step in steps)],
    }
