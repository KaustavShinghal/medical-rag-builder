"""Execute raw retrieval and the real local MCP evidence workflow on fictional cases.

Usage (Linux on an isolated PostgreSQL 16 + pgvector study cluster):
  MMB_ADMIN_DSN='host=/absolute/socket port=... dbname=postgres user=...' \
  MMB_MODEL_DIR=/path/to/pinned/bge-small-en-v1.5 \
  python evaluation/retrieve.py cases.json /tmp/synthetic-study/dev dev

Only the case corpus and question text are inputs. Options, answers and gold evidence
are never used to retrieve, rank, select or verify documents. Results preserve ranked
source IDs and a separate case-level claim-gate verdict per document.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter
from uuid import uuid4

CODE_ROOT = Path(__file__).resolve().parents[1]
if str(CODE_ROOT) not in sys.path:
    sys.path.insert(0, str(CODE_ROOT))

import psycopg
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from medrag.offline_embeddings import LocalEmbeddings, MODEL, MODEL_HASH, TOKENIZER_HASH
from evaluation.pg_study import assertion_id, baseline_rankings, digest, private_json, provision, read_id, validate_admin_dsn


SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
DATE_ROLES = {"specimen", "event", "consultation", "historical", "report"}
DOC_FIELDS = {"id", "text", "concept", "kind", "status", "date", "date_role", "raw_value", "raw_unit", "approved"}
RANKING_BUDGET = 5
GATE_BATCH = 6


def require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_corpus(cases: list, split: str) -> list:
    require(isinstance(cases, list), "Corpus must be an array of fictional cases")
    case_ids, doc_ids, question_ids = set(), set(), set()
    selected = []
    for case in cases:
        require(isinstance(case, dict) and set(case) == {"case_id", "split", "documents", "questions"},
                "Case must contain only retrieval inputs, never answer or gold fields")
        case_id = case["case_id"]
        require(isinstance(case_id, str) and SAFE_ID.fullmatch(case_id) and case_id not in case_ids,
                "Case IDs must be unique simple ASCII identifiers")
        case_ids.add(case_id)
        require(case["split"] in {"dev", "test"}, "Unknown case split")
        require(isinstance(case["documents"], list) and isinstance(case["questions"], list)
                and bool(case["documents"]) and bool(case["questions"]), "Each case needs documents and questions")
        for doc in case["documents"]:
            require(isinstance(doc, dict) and set(doc) == DOC_FIELDS, "Document is not the declared retrieval schema")
            doc_id, body = doc["id"], doc["text"]
            require(isinstance(doc_id, str) and SAFE_ID.fullmatch(doc_id) and doc_id not in doc_ids,
                    "Document IDs must be globally unique simple ASCII identifiers")
            doc_ids.add(doc_id)
            require(isinstance(body, str) and 1 <= len(body) <= 800 and bool(body.strip()),
                    "Each document must be a single bounded approved-evidence excerpt (up to 800 characters)")
            for name, limit in (("concept", 256), ("kind", 64), ("status", 64)):
                require(isinstance(doc[name], str) and 1 <= len(doc[name]) <= limit and doc[name].strip() == doc[name],
                        f"Invalid document {name}")
            require(type(doc["approved"]) is bool and doc["date_role"] in DATE_ROLES, "Invalid document approval/date role")
            if doc["date"] is not None:
                require(isinstance(doc["date"], str) and date.fromisoformat(doc["date"]).isoformat() == doc["date"],
                        "Document date must be an exact ISO day")
                require(doc["date"] in body, "A structured date must be present literally in its supplied fictional excerpt")
            for name, limit in (("raw_value", 256), ("raw_unit", 64)):
                value = doc[name]
                if value is not None:
                    require(isinstance(value, str) and len(value) <= limit and value in body,
                            f"Structured {name} must occur in its fictional excerpt")
            require(doc["raw_value"] is not None or doc["raw_unit"] is None, "An absent value cannot have a unit")
        require(any(doc["approved"] for doc in case["documents"]), "Each case needs an approved corpus")
        for question in case["questions"]:
            require(isinstance(question, dict) and set(question) == {"qid", "question", "options"},
                    "Question must contain only ID, question and options")
            qid, phrasing = question["qid"], question["question"]
            require(isinstance(qid, str) and SAFE_ID.fullmatch(qid) and qid not in question_ids,
                    "Question IDs must be globally unique simple ASCII identifiers")
            question_ids.add(qid)
            require(isinstance(phrasing, str) and 1 <= len(phrasing) <= 400 and phrasing.strip() == phrasing,
                    "Question must fit the local MCP investigation input")
        if case["split"] == split:
            selected.append(case)
    require(bool(selected), "No fictional cases in selected split")
    require(len(selected) <= 999, "Selected split has too many cases")
    return selected


class TracedMCP:
    def __init__(self, session, trace, release_id):
        self.session = session
        self.trace = trace
        self.release_id = release_id
        self.counts = Counter()

    def log(self, row):
        self.trace.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        self.trace.flush()

    async def discover(self):
        started = perf_counter()
        response = await self.session.list_tools()
        names = [tool.name for tool in response.tools]
        self.log({"action": "list_tools", "tool_names": names, "seconds": perf_counter() - started})
        needed = {"get_tool_guide", "get_history_overview", "get_question_context", "investigate_history",
                  "get_evidence", "review_clinical_claims"}
        require(needed <= set(names), "Candidate MCP tool catalog is incomplete")
        return names

    async def call(self, name: str, arguments: dict, *, stage: str, qid=None, expect_error=False):
        started = perf_counter()
        response = await self.session.call_tool(name, arguments=arguments)
        packed = response.model_dump(mode="json", by_alias=True)
        elapsed = perf_counter() - started
        self.counts[name] += 1
        errored = bool(packed.get("isError", packed.get("is_error", False)))
        self.log({"action": "call_tool", "tool": name, "stage": stage, "qid": qid,
                  "arguments": arguments, "seconds": elapsed, "is_error": errored, "response": packed})
        if errored != expect_error:
            raise RuntimeError(f"Unexpected real MCP response ({name}, {stage}); see case tool trace")
        if errored:
            return None
        body = packed.get("structuredContent", packed.get("structured_content"))
        if body is None:
            # The SDK may expose only the protocol text content on older compatible releases.
            messages = [message["text"] for message in packed.get("content", []) if message.get("type") == "text"]
            require(len(messages) == 1, "MCP response omitted its single JSON envelope")
            body = json.loads(messages[0])
        require(isinstance(body, dict) and body.get("release_id") == self.release_id and bool(body.get("scope")),
                f"Unexpected MCP scope for {name}")
        return body


def literal_claim(doc: dict) -> dict:
    claim = {"concept": doc["concept"], "assertion_ids": [assertion_id(doc["id"])],
             "date": doc["date"], "date_role": doc["date_role"], "temporal_scope": "recorded",
             "expected_status": doc["status"]}
    if doc["raw_value"] is not None:
        claim.update(raw_value=doc["raw_value"], raw_unit=doc["raw_unit"] or "")
    return claim


def check_accepted_fact(body: dict, index: int, doc: dict, check: dict) -> None:
    facts = [result for result in body["verified_claims"] if result["claim_index"] == index]
    require(len(facts) == 1 and len(facts[0]["facts"]) == 1, "Accepted gate verdict omitted the exact verified fact")
    fact = facts[0]["facts"][0]
    evidence = check["citation_checks"]
    require(fact["source_id"] == doc["id"] and fact["assertion_id"] == assertion_id(doc["id"])
            and fact["reading_id"] == read_id(doc["id"]) and fact["date"] == doc["date"]
            and len(evidence) == 1 and evidence[0]["check"] == "matches" and evidence[0]["original_verified"] is True,
            "Accepted gate verdict did not verify the bound original and claim")


async def precompute_gates(mcp: TracedMCP, case: dict) -> tuple[dict, dict, float]:
    started = perf_counter()
    outcomes = {}
    claims = []
    claim_docs = []
    for doc in case["documents"]:
        if not doc["approved"]:
            outcomes[doc["id"]] = {"status": "not_submitted", "reasons": ["outside_approved_scope"]}
        elif doc["date"] is None:
            outcomes[doc["id"]] = {"status": "not_submitted", "reasons": ["exact_claim_date_unavailable"]}
        else:
            claims.append(literal_claim(doc))
            claim_docs.append(doc)
    for offset in range(0, len(claims), GATE_BATCH):
        batch = claims[offset:offset + GATE_BATCH]
        doc_batch = claim_docs[offset:offset + GATE_BATCH]
        result = await mcp.call("review_clinical_claims", {"claims": batch}, stage="case_gate_precompute")
        require(result["counts"]["proposed"] == len(batch) and len(result["checks"]) == len(batch), "Gate batch count mismatch")
        for index, (doc, check) in enumerate(zip(doc_batch, result["checks"], strict=True)):
            require(check["claim_index"] == index and check["status"] in {"verified", "withheld"}, "Malformed gate verdict")
            if check["status"] == "verified":
                check_accepted_fact(result, index, doc, check)
            outcomes[doc["id"]] = {"status": check["status"], "reasons": check["reasons"],
                                   "citation_checks": check["citation_checks"]}
    gate_seconds = perf_counter() - started

    controls = {}
    if case["split"] == "dev":
        target = next((doc for doc in claim_docs if outcomes[doc["id"]]["status"] == "verified"), None)
        require(target is not None, "Dev case has no positive claim for the invalid claim controls")
        wrong = next((doc for doc in claim_docs if doc["kind"] != target["kind"] and
                      doc["concept"].casefold() != target["concept"].casefold()), None)
        require(wrong is not None, "Dev case has no distinct approved concept for the wrong-citation control")
        wrong_day = (date.fromisoformat(target["date"]) - timedelta(days=1)).isoformat()
        date_claim = {**literal_claim(target), "date": wrong_day}
        cite_claim = {**literal_claim(target), "assertion_ids": [assertion_id(wrong["id"])]}
        result = await mcp.call("review_clinical_claims", {"claims": [date_claim, cite_claim]}, stage="dev_invalid_claim_controls")
        require(len(result["checks"]) == 2 and result["counts"]["verified"] == 0 and result["counts"]["withheld"] == 2,
                "Dev incorrect-date or wrong-citation claim was unexpectedly accepted")
        for name, check in zip(("incorrect_date", "wrong_citation"), result["checks"], strict=True):
            controls[name] = check
    return outcomes, controls, gate_seconds


def item_source(item: dict, allowed: set[str]) -> str:
    source_id = item.get("source_id")
    require(source_id in allowed and item.get("assertion_id") == assertion_id(source_id)
            and item.get("reading_id") == read_id(source_id), "MCP returned a citation outside its bound fictional approval")
    return source_id


def verify_evidence(item: dict, doc: dict) -> None:
    expected = doc["text"]
    require(item_source(item, {doc["id"]}) == doc["id"] and item["revision"] == 1
            and item["anchor"] == {"char_start": 0, "char_end": len(expected)}
            and digest(item["excerpt"]) == digest(expected)
            and item["concept"] == doc["concept"] and item["kind"] == doc["kind"] and item["status"] == doc["status"]
            and item["raw_value"] == doc["raw_value"] and item["raw_unit"] == doc["raw_unit"],
            "MCP evidence drill-down did not match the imported structured claim and original excerpt")


async def rank_mcp_question(mcp: TracedMCP, question: dict, approved: dict) -> tuple[list, dict, float, dict]:
    started = perf_counter()
    previous_calls = mcp.counts.copy()
    qid = question["qid"]
    text = question["question"]
    allowed = set(approved)
    context = await mcp.call("get_question_context", {"question": text, "limit_per_subject": RANKING_BUDGET},
                             stage="question_retrieval", qid=qid)
    groups = context["groups"]
    ranked = []
    origins = {}
    # Consume the actual evidence vectors in round-robin order across question subject groups.
    # This preserves the MCP's within-group preference and ensures different subjects compete equally.
    for number in range(RANKING_BUDGET):
        for group_number, group in enumerate(groups):
            if number >= len(group["evidence"]):
                continue
            item = group["evidence"][number]
            source = item_source(item, allowed)
            if source not in origins:
                ranked.append(source)
                origins[source] = {"tool": "get_question_context", "group": group_number,
                                   "rank_in_group": number + 1, "match_basis": item.get("match_basis")}
    fallback_used = len(ranked) < RANKING_BUDGET
    if fallback_used:
        investigation = await mcp.call("investigate_history", {"question": text}, stage="question_fallback", qid=qid)
        for index, item in enumerate(investigation["ranked_context"]["items"], 1):
            source = item_source(item, allowed)
            if source not in origins:
                ranked.append(source)
                origins[source] = {"tool": "investigate_history", "rank": index}
    for source in ranked:
        evidence = await mcp.call("get_evidence", {"assertion_id": assertion_id(source)}, stage="question_evidence", qid=qid)
        verify_evidence(evidence["item"], approved[source])
    signals = {"origin": origins, "question_context_group_count": len(groups),
               "question_context_search_modes": sorted({mode for group in groups for mode in group["search_modes"]}),
               "investigation_fallback_used": fallback_used, "evidence_verified": len(ranked)}
    calls = dict(mcp.counts - previous_calls)
    return ranked, signals, perf_counter() - started, calls


async def run_case(case: dict, database, encoder, model_dir: Path, results) -> dict:
    # Restrict the child environment to known synthetic study settings. No API keys or writer DSN.
    child_env = {"PRIVATE_DATA_ROOT": str(database.root), "MEDRAG_MCP_POLICY": str(database.policy),
                 "MEDRAG_READ_DATABASE_URL": database.reader_dsn, "MEDRAG_RELEASE_ID": database.release_id,
                 "MEDRAG_MCP_EMBEDDING_MODE": "local", "MEDRAG_MCP_MODEL_DIR": str(model_dir),
                 "MEDRAG_CLAIM_TIMEZONE": "UTC", "PYTHONPATH": str(CODE_ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    process = StdioServerParameters(command=sys.executable, args=["-m", "medrag.local_mcp", "--transport", "stdio"],
                                    env=child_env, cwd=str(CODE_ROOT))
    with (database.root / "mcp-trace.jsonl").open("w", encoding="utf-8") as trace, \
            (database.root / "mcp-stderr.log").open("w", encoding="utf-8") as stderr:
        startup = perf_counter()
        async with stdio_client(process, errlog=stderr) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                mcp = TracedMCP(session, trace, database.release_id)
                mcp.log({"action": "initialize", "response": init.model_dump(mode="json", by_alias=True),
                         "seconds": perf_counter() - startup})
                discovered = await mcp.discover()
                await mcp.call("get_tool_guide", {}, stage="case_discovery")
                overview = await mcp.call("get_history_overview", {}, stage="case_discovery")
                approved = {doc["id"]: doc for doc in case["documents"] if doc["approved"]}
                coverage = overview["approved_coverage"]
                require(coverage["approved_bindings_checked"] == len(approved)
                        and coverage["reanchored_findings"] == len(approved)
                        and coverage["unavailable_approved_bindings"] == 0, "MCP policy did not project the complete approved synthetic corpus")
                for doc in case["documents"]:
                    if not doc["approved"]:
                        await mcp.call("get_evidence", {"assertion_id": assertion_id(doc["id"])},
                                       stage="quarantine_control", expect_error=True)
                case_setup_seconds = perf_counter() - startup
                gate_outcomes, controls, gate_seconds = await precompute_gates(mcp, case)
                validated = sorted(source for source, outcome in gate_outcomes.items() if outcome["status"] == "verified")
                private_json(database.root / "gate-outcomes.json", {"documents": gate_outcomes, "dev_invalid_controls": controls,
                                                                         "case_precompute_seconds": gate_seconds})
                with psycopg.connect(database.reader_dsn) as reader:
                    for question in case["questions"]:
                        rankings, signals, timings = baseline_rankings(reader, encoder, question["question"])
                        e, e_signals, e_seconds, calls = await rank_mcp_question(mcp, question, approved)
                        for arm, ranking in (rankings | {"E": e}).items():
                            require(len(ranking) == len(set(ranking)) and set(ranking) <= set(approved),
                                    f"Ranking {arm} violated the common approval scope")
                        require(set(rankings["B"]) == set(approved), "Dense baseline did not cover every approved document")
                        row = {"qid": question["qid"], "case_id": case["case_id"], **rankings, "E": e,
                               "validated": validated, "E_validated": [source for source in e if source in validated],
                               "signals": {**signals, "E": e_signals},
                               "timing": {**timings, "E_seconds": e_seconds}, "mcp_question_tool_calls": calls,
                               "mcp_question_error_count": 0, "approved_document_count": len(approved),
                               "mcp_database": database.name, "mcp_release_id": database.release_id}
                        results.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                        results.flush()
                audit = {**database.evidence, "case_id": case["case_id"], "split": case["split"],
                         "mcp_initialized": True, "mcp_transport": "SDK stdio", "mcp_tools_discovered": discovered,
                         "mcp_tool_call_counts": dict(mcp.counts), "mcp_scope_coverage": coverage,
                         "mcp_setup_seconds": case_setup_seconds, "gate_case_precompute_seconds": gate_seconds,
                         "gate_verdict_counts": dict(Counter(outcome["status"] for outcome in gate_outcomes.values())),
                         "dev_invalid_control_count": len(controls), "quarantine_controls": len(case["documents"]) - len(approved),
                         "questions_completed": len(case["questions"])}
    private_json(database.root / "case-audit.json", audit)
    return audit


async def run(cases_path: Path, output: Path, split: str) -> None:
    source_bytes = cases_path.read_bytes()
    cases = validate_corpus(json.loads(source_bytes), split)
    output = output.resolve()
    require(not output.is_relative_to(CODE_ROOT) and not CODE_ROOT.is_relative_to(output),
            "Synthetic study output must be outside the source checkout")
    require(not (output / "results.jsonl").exists(), "Select a fresh output folder to preserve prior study runs")
    require(os.name == "posix", "The candidate's private original access and local MCP require Linux/WSL")
    admin_dsn = os.environ["MMB_ADMIN_DSN"]
    cluster = validate_admin_dsn(admin_dsn)
    model_dir = Path(os.environ["MMB_MODEL_DIR"]).resolve(strict=True)
    encoder = LocalEmbeddings(model_dir)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.chmod(0o700)
    run_id = uuid4().hex[:12]
    audit_path = output / "run-audit.json"
    audit = {"run_id": run_id, "split": split, "scope": "fictional approved documents only, identical across A/B/C/E",
             "cases_sha256": sha256(source_bytes).hexdigest(), "case_count": len(cases),
             "question_count": sum(len(case["questions"]) for case in cases), "database_cluster": cluster,
             "embedding_model": MODEL, "model_sha256": MODEL_HASH, "tokenizer_sha256": TOKENIZER_HASH,
             "question_input": "question only, options/gold ignored", "top_k": RANKING_BUDGET,
             "ranking_protocol": {"A": "PostgreSQL FTS simple, OR-expanded token query and ts_rank_cd",
                                  "B": "pinned offline BGE with query prefix, pgvector cosine distance",
                                  "C": "union reciprocal rank fusion k=60 across A and B",
                                  "E": "real candidate MCP SDK stdio, context evidence round-robin across ordered subject groups; "
                                       "if fewer than 5 unique sources, append ranked_context from investigate_history; then exact get_evidence for all returned sources"},
             "gate_protocol": "real review_clinical_claims in batches of up to six single-document claims, separately precomputed; "
                              "undated or unapproved documents have no eligible claim submission; dev also tests wrong day and citation",
             "gate_provenance": "synthetic approved structured facts marked human_confirmed to exercise the deployed policy contract; "
                                "no real human review or clinical record implied",
             "case_setup_cost_excluded_from_question_timings": True, "cases": [], "completed": False}
    private_json(audit_path, audit)
    started = perf_counter()
    with (output / "results.jsonl").open("x", encoding="utf-8") as results:
        for number, case in enumerate(cases, 1):
            root = output / f"case-{number:03d}"
            root.mkdir(mode=0o700)
            database = provision(admin_dsn, case, root, run_id, number, encoder)
            case_audit = await run_case(case, database, encoder, model_dir, results)
            audit["cases"].append(case_audit)
            private_json(audit_path, audit)
            print(f"{split}: completed case {number}/{len(cases)} ({len(case['questions'])} questions)", flush=True)
    audit["completed"] = True
    audit["elapsed_seconds"] = perf_counter() - started
    private_json(audit_path, audit)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("split", choices=("dev", "test"))
    args = parser.parse_args()
    asyncio.run(run(args.cases, args.output, args.split))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
