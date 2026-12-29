"""Generate deterministic fictional cases and a separate private answer key.

Usage: python generate.py OUTPUT_DIRECTORY
Only question, options and the evaluated arm's context belong in reader input.
"""
import hashlib
import json
from pathlib import Path
import random
import sys

if __package__:
    from .profiles import PROFILES, NOTES
else:
    from profiles import PROFILES, NOTES


def opaque(prefix, *parts):
    material = "QA-v1|" + "|".join(map(str, parts))
    return prefix + hashlib.sha256(material.encode("ascii")).hexdigest()[:14]


def choose(i, *items):
    return items[i % len(items)]


def history(i, twin):
    primary, (lab, unit, early, hist, value_a, value_b), m, p, a, diary, side = PROFILES[i]
    split = "dev" if i < 2 else "test"
    case_id = opaque("c", i, twin)
    documents, questions, gold = [], [], []
    evidence = {}
    year = 2017 + i % 8
    dates = [f"{year}-{month:02d}-{1 + (i*7 + month*5) % 27:02d}" for month in range(1, 13)]
    old = f"{year-1}-12-15"
    jan, feb, mar, apr, may, jun, jul, aug, sep, octo, nov, dec = dates

    def doc(key, name, kind, status, date, role, body, value=None, units=None, approved=True):
        doc_id = opaque("d", i, twin, key)
        evidence[key] = doc_id
        label = "FICTIONAL" if approved else "FICTIONAL OTHER PERSON | EXCLUDED"
        text = f"{label} | {date or 'Date missing'} | {body}"
        documents.append(dict(id=doc_id, text=text, concept=name, kind=kind, status=status,
                              date=date, date_role=role, raw_value=value, raw_unit=units,
                              approved=approved))

    # Rotate control topics so each appears equally often in each test role.
    if i < 2:
        remaining = ([3, 2, 1], [1, 0, 3])[i]
    else:
        block = (i - 2) // 4
        remaining = [(primary + 1 + (block + k) % 3) % 4 for k in range(3)]
    withhold = remaining[0] if i in (1, 2, 3, 5, 7, 8, 12) else None
    date_task = i in (0, 3, 6, 8, 10)
    # Rotate which version is positive, and vary the unchanged facts independently.
    # Counterbalance control outcomes across families. These never depend on twin.
    variants = [i in indices for indices in (
        (1, 4, 7, 9, 11, 13), (0, 4, 5, 7, 9, 11), (0, 3, 6, 9, 11), (1, 4, 6, 9, 12))]
    variants[primary] = bool(twin ^ (i // 4 % 2))
    second, taking, completed, confirmed = variants
    latest = value_b if second else value_a
    result = f"{latest} {unit}"
    previous = f"{hist} {unit}"
    first = f"{early} {unit}"
    clock = " Draw time 11:30." if i == 12 else ""
    doc("first", lab, "lab_result", "reported", jan, "specimen", choose(i + i//4,
        f"Collection record. {lab} measured at {first}.",
        f"{lab} | Sample result {first}.",
        f"Specimen log - {lab} = {first}.",
        f"Lab slip. {lab} {first} on this draw.") + clock, early, unit)
    table = choose(i + i//4,
        f"{lab} | Previous ({old}) {previous} | This draw {result}.",
        f"Current specimen {lab} = {result}. Archived {old} comparator = {previous}.",
        f"{lab} trend sheet. Historical column {old} shows {previous}. Collected today {result}.",
        f"Sample collected for {lab}. Today {result} | Prior {previous} from {old}.")
    if withhold == 0:
        table = (f"{lab} sheet. Archived {old} result {previous}. Today's field is unreadable."
                 if i == 5 else f"{lab} | This sample pending | Prior {old} {previous}.")
    doc("last", lab, "lab_result", "unknown" if withhold == 0 else "reported", sep, "specimen",
        table, None if withhold == 0 else latest, None if withhold == 0 else unit)
    use = (choose(i//2, "Reports taking it now.", "Still taking this by own account.",
                  "Patient confirms ongoing use.") if taking else
           choose(i//2, "Reports stopping it.", "Stopped, per patient.", "Patient says use has ceased."))
    done = (choose(i//2, "Performed today.", "Exam completed.", "Procedure carried out.") if completed else
            choose(i//2, "Cancelled before it began.", "Cancelled without testing.", "Cancelled, never performed."))
    dx = (choose(i//2, "Diagnosis confirmed.", "Confirmed on review.", "Now established.") if confirmed else
          choose(i//2, "Ruled out.", "Diagnosis excluded.", "Specifically ruled out on review."))
    rx, review, plan, visit, query, decision = [
        s.format(m=m, p=p, a=a, use=use, done=done, dx=dx) for s in NOTES[i]]
    if withhold == 1:
        review = {1: f"Intake lists the {m} order. Actual use not checked.",
                  2: f"Phone call about {m}. Patient unsure whether still taking this.",
                  12: f"{m} appears in the list copied from February. Use not verified."}[i]
    elif withhold == 2:
        visit = f"{p} desk. Appointment on file, outcome box left blank."
    elif withhold == 3:
        decision = f"Review regarding {a} was interrupted. No assessment entered."
    plan += {5: " Send to North Hospital.", 7: " Destination West Center."}.get(i, "")
    query += {1: " Symptoms for seven days.", 2: " Two days of symptoms."}.get(i, "")
    doc("rx", m, "medication", "prescribed", feb, "consultation", rx)
    doc("use", m, "medication", "unknown" if withhold == 1 else
        "reported_taking" if taking else "stopped", jun, "event", review)
    doc("plan", p, "procedure", "planned", mar, "consultation", plan)
    doc("done", p, "procedure", "unknown" if withhold == 2 else
        "completed" if completed else "cancelled", jul, "event", visit)
    doc("query", a, "assessment", "suspected", apr, "consultation", query)
    doc("dx", a, "assessment", "unknown" if withhold == 3 else
        "confirmed" if confirmed else "negated", aug, "consultation", decision)
    doc("loose", diary, "note", "unknown", None, "event",
        f"Loose page of the {diary}. Last line mentions {side}.")
    index = choose(i,
        f"Filed {diary} today. The date of the last entry is missing.",
        f"Reviewed {diary}. Cannot date its final entry.",
        f"Received {diary}. Last entry undated. Today's stamp records receipt only.")
    if date_task and withhold is not None:
        index = (f"Reviewed undated {diary}. Author dates the last entry to {jun}."
                 if i == 3 else f"{diary} filed. Patient confirms final entry written on {apr}.")
    doc("index", diary, "note", "reported" if date_task and withhold is not None else "unknown",
        octo, "event", index)
    doc("other", side, "note", "reported", may, "consultation",
        f"Visit for {side}. Follow-up arranged for {nov}.")
    doc("foreign", lab, "lab_result", "reported", dec, "specimen",
        f"Separate chart. {lab} result {first}. This person's {diary} ended on {may}.",
        early, unit, False)

    def ask(group, task, prompt, choices, answer, refs, refusal=False):
        if group is not None and group == withhold:
            refusal, answer = True, choices[-1]
        qid = opaque("q", i, twin, task)
        # Fixed before evaluation to balance correct option positions by split.
        # No reader output or retrieval result was used for the seed selection.
        seed = 437 if split == "dev" else 591
        opts = sorted(choices, key=lambda option: opaque("o", seed, i, task, option))
        questions.append(dict(qid=qid, question=prompt, options=opts))
        gold.append(dict(qid=qid, case_id=case_id, split=split, family=f"F{i+1:02}",
                         twin="AB"[twin], task=task, changed=group == primary, refusal=refusal,
                         choice=opts.index(answer), citations=[evidence[k] for k in refs]))

    unknown = "Not recorded"
    use_now = "Reported ongoing use" if taking else "Reported stopping"
    event = "Completed" if completed else "Cancelled"
    state = "Confirmed" if confirmed else "Ruled out"
    higher = float(latest) > float(early)
    movement = "increased" if higher else "decreased"

    def detail(group):
        unknown = ["No current value", "Actual use unclear", "No outcome recorded",
                   "No assessment recorded"][group]
        if group == 0:
            ask(0, "lab_detail", choose(i//4,
                f"Which {lab} result belongs to the {sep} draw itself?",
                f"On the {sep} {lab} sheet, what is the current sample value?",
                f"Read the {lab} entry for {sep}, excluding the comparison column."),
                [f"{value_a} {unit}", f"{value_b} {unit}", previous, unknown], result, ["last"])
        elif group == 1:
            ask(1, "use_detail", choose(i//4,
                f"What did the patient report about {m} use on {jun}?",
                f"Which statement about {m} is supported at the June review in {year}?",
                f"At the {jun} check, how was actual {m} use described?"),
                ["Reported ongoing use", "Reported stopping", "Reported never starting", unknown],
                use_now, ["use"])
        elif group == 2:
            ask(2, "procedure_detail", choose(i//4,
                f"What happened to {p} at the July appointment in {year}?",
                f"How does the {jul} entry describe the status of {p}?",
                f"Which disposition was recorded for {p} on {jul}?"),
                ["Completed", "Cancelled", "Rescheduled", unknown], event, ["done"])
        else:
            ask(3, "assessment_detail", choose(i//4,
                f"How did the {aug} review classify {a}?",
                f"What conclusion was documented about {a} in August {year}?",
                f"Which status for {a} is supported by the later clinical review?"),
                ["Confirmed", "Ruled out", "Recorded as suspected", unknown], state, ["dx"])

    def composite(group):
        unknown = ["No comparable pair of results", "Order or later use not established",
                   "Plan or outcome not documented", "No clear sequence documented"][group]
        if group == 0:
            opts = [f"From {first}, increased", f"From {first}, decreased",
                    f"From {previous}, {choose(i//4, 'increased', 'decreased')}", unknown]
            ask(0, "lab_change", choose(i//4,
                f"What was the January {year} {lab} value and how did September compare?",
                f"Give the starting {lab} reading on {jan} and direction of change by {sep}.",
                f"Compare {lab} samples from {jan} and {sep}. Select the baseline and direction."),
                opts, f"From {first}, {movement}", ["first", "last"])
        elif group == 1:
            opts = [f"Prescribed {feb}, reported ongoing use", f"Prescribed {feb}, reported stopping",
                    f"Prescribed {jun}, reported ongoing use", unknown]
            ask(1, "use_history", choose(i//4,
                f"Pair the {m} prescription date with the patient's later report of use.",
                f"When was {m} prescribed, and what did the patient say in June?",
                f"Reconstruct the documented {m} order date and follow-up use together."),
                opts, opts[0 if taking else 1], ["rx", "use"])
        elif group == 2:
            opts = [f"Planned {mar}, completed", f"Planned {mar}, cancelled",
                    f"Planned {jul}, completed", unknown]
            ask(2, "procedure_history", choose(i//4,
                f"Which pair gives the planning date and subsequent outcome for {p}?",
                f"When was {p} first requested and did it go ahead?",
                f"Trace {p} from the initial plan date to the July disposition."),
                opts, opts[0 if completed else 1], ["plan", "done"])
        else:
            opts = ["Suspected then confirmed", "Suspected then ruled out",
                    "Confirmed at both visits", unknown]
            ask(3, "assessment_history", choose(i//4,
                f"How did the assessment of {a} evolve from April to August {year}?",
                f"Compare the initial impression of {a} with the follow-up conclusion.",
                f"Which pair of assessments for {a} fits both {apr} and {aug}?"),
                opts, opts[0 if confirmed else 1], ["query", "dx"])

    detail(primary)
    composite(primary)
    detail(remaining[0])
    composite(remaining[1])
    if date_task:
        answer = {3: jun, 8: apr}.get(i, unknown)
        ask(None, "entry_date", choose(i//3,
            f"According to the {octo} note, when was the last {diary} entry written?",
            f"When was the final entry in the {diary} written, according to the October {year} note?",
            f"What exact date does the October note establish for the last {diary} entry?"),
            [octo, may, jun if i % 2 else apr, unknown], answer, ["index"], answer == unknown)
    else:
        prompts = [
            (f"What clock time was the January {year} {lab} specimen collected?",
             ["08:10", "11:30", "16:45"], "first"),
            (f"What duration was specified in the February {year} prescription for {m}?",
             ["One week", "Ten days", "One month"], "rx"),
            (f"Which facility was named in the March {year} plan for {p}?",
             ["East Clinic", "North Hospital", "West Center"], "plan"),
            (f"How many days of symptoms were recorded in the April {year} impression of {a}?",
             ["Two", "Seven", "Thirty"], "query")]
        prompt, opts, ref = prompts[remaining[2]]
        answer = {1: "Seven", 2: "Two", 5: "North Hospital", 7: "West Center",
                  12: "11:30"}.get(i, unknown)
        ask(None, "record_detail", prompt, opts + [unknown], answer, [ref], answer == unknown)
    # Matched ordering within a family, opaque identifiers and interleaved families.
    random.Random(opaque("s", i)).shuffle(documents)
    random.Random(opaque("t", i)).shuffle(questions)
    return dict(case_id=case_id, split=split, documents=documents, questions=questions), gold


def generate():
    cases, gold = [], []
    for i in range(len(PROFILES)):
        for twin in (0, 1):
            case, rows = history(i, twin)
            cases.append(case)
            gold.extend(rows)
    cases.sort(key=lambda c: (c["split"], c["case_id"]))
    gold.sort(key=lambda r: r["qid"])
    return cases, gold


def main(target):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    cases, gold = generate()
    for name, obj in (("cases", cases), ("gold", gold)):
        (target / (name + ".json")).write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
