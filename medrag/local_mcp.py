"""Scoped medical evidence and whole-history tools over local MCP."""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
from pathlib import Path
import stat
import sys
from typing import Annotated, Literal

import anyio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations
import psycopg
from psycopg.conninfo import conninfo_to_dict
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .cli import _reader_repository
from .clinical_claim_gate import ClinicalClaim
from .config import private_path, private_root as configured_private_root
from .local_mcp_evidence import LocalEvidence
from .mcp_catalog import FULL_INSTRUCTIONS, TOOL_CATALOG, build_tool_guide
from .whole_history import WholeHistoryEvidence
from .investigator import Investigator, SCHEMAS


Concept = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
IsoDay = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
DateRole = Literal["event", "specimen", "result", "consultation", "report", "historical", "start", "stop"]
Comparator = Literal["<", "<=", "≤", ">", ">=", "≥", "=", "~", "≈", "range"]
EvidenceID = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
MAX_RESPONSE_BYTES = 48 * 1024
MAX_REQUEST_BYTES = 32 * 1024
HTTP_HOST = "127.0.0.1"


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SearchInput(ToolInput):
    query: Query = Field(description="Clinical topic or short natural-language query for approved records.")
    limit: int = Field(default=8, ge=1, le=18)


class MeasurementsInput(ToolInput):
    concept: Concept = Field(description="A named laboratory test or measure, such as ferritin.")
    limit: int = Field(default=25, ge=1, le=40)
    date_from: IsoDay | None = None
    date_to: IsoDay | None = None


class EpisodeInput(ToolInput):
    query: Query = Field(description="Question about a single documented clinical issue or care episode.")
    concepts: list[Concept] = Field(min_length=1, max_length=6, description="Clinical concepts to examine for this episode.")
    limit: int = Field(default=12, ge=1, le=24)


class EvidenceInput(ToolInput):
    assertion_id: EvidenceID = Field(description="Approved assertion ID from a prior tool result.")


class ClaimInput(ToolInput):
    concept: Concept
    raw_value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    raw_unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]
    date_role: DateRole
    date: IsoDay
    operator: Comparator | None = None


class HistoryWindow(ToolInput):
    date_from: IsoDay | None = Field(default=None, description="Start of the requested record window, YYYY-MM-DD.")
    date_to: IsoDay | None = Field(default=None, description="End of the requested record window, YYYY-MM-DD.")
    as_of: IsoDay | None = Field(default=None, description="Historical cutoff. Exclude evidence whose availability by this day cannot be established.")


class HistoryOverviewInput(HistoryWindow):
    focus: Concept | None = Field(default=None, description="Optional condition, topic or clinical term. Omit for the whole approved history.")


class HistoryInvestigationInput(HistoryWindow):
    question: Query = Field(description="Open-ended clinical history question to investigate across the approved scope.")
    concepts: list[Concept] = Field(default_factory=list, max_length=8, description="Optional named concepts for whole-history comparisons and anchors.")


class HistoryQuestionInput(HistoryWindow):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1600)] = Field(
        description="The actual clinical question, including all issues it asks about.")
    subjects: list[Concept] = Field(default_factory=list, max_length=6, description=
        "Separate conditions, tests or clinical questions for a multi-topic request. Plain-language phrases are accepted.")
    recent_context: Concept | None = Field(default=None, description=
        "Optional short preceding subject clue for a follow-up question without a recognized clinical term.")
    limit_per_subject: int = Field(default=3, ge=1, le=5, description="Maximum evidence examples for each subject.")


class HistoryPeriod(ToolInput):
    start: IsoDay
    end: IsoDay


class HistoryComparisonInput(ToolInput):
    concepts: list[Concept] = Field(min_length=1, max_length=6)
    first_period: HistoryPeriod
    second_period: HistoryPeriod
    date_role: DateRole = "specimen"
    as_of: IsoDay | None = None


class HistoryAuditInput(ToolInput):
    concept: Concept
    assertion_ids: list[EvidenceID] = Field(default_factory=list, max_length=10)
    competing_concepts: list[Concept] = Field(default_factory=list, max_length=3)
    opposing_concepts: list[Concept] = Field(default_factory=list, max_length=3)
    expected_status: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None = None
    expected_presence: bool | None = None
    presence_basis: Literal["finding", "record"] = "finding"
    expected_change: Literal["increase", "decrease", "unchanged"] | None = None
    raw_value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    raw_unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None
    date_role: DateRole | None = None
    date: IsoDay | None = None
    operator: Comparator | None = None
    as_of: IsoDay | None = None


class ClinicalReviewInput(ToolInput):
    claims: list[ClinicalClaim] = Field(min_length=1, max_length=6, description="The specific dated facts to verify before reporting them. Include the proposed recorded status for positive, negated, or uncertain findings.")


class TimelineInput(HistoryWindow):
    concepts: list[Concept] = Field(default_factory=list, max_length=8, description="Optional clinical concept names. Omit for all approved topics.")
    limit: int = Field(default=25, ge=1, le=40, description="Maximum number of records in this page.")
    cursor: Annotated[str, StringConstraints(min_length=1, max_length=2048)] | None = Field(
        default=None, description="Opaque next_cursor from the same tool, snapshot, and filters.")


class FollowupsInput(ToolInput):
    concepts: list[Concept] = Field(default_factory=list, max_length=8, description="Optional concept filters. Omit to review all approved follow-up candidates.")
    as_of: IsoDay | None = Field(default=None, description="Optional historical cutoff for available evidence.")
    limit: int = Field(default=20, ge=1, le=30, description="Maximum number of follow-up items to return.")
    include_resolved: bool = Field(default=False, description="Include episodes with an explicitly recorded resolution.")


class RelatedInput(EvidenceInput):
    limit: int = Field(default=12, ge=1, le=18, description="Maximum related evidence entries to return.")


class SourceLeadInput(ToolInput):
    query: Query = Field(description="Patient-record concept or short wording to match inside approved evidence.")
    limit: int = Field(default=12, ge=1, le=18, description="Maximum source positions to return.")


class LocalAnalysisInput(HistoryWindow):
    concept: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] = Field(
        description="One named test or recorded clinical concept to analyze.")
    operation: Literal["trend", "comparison", "intervals", "missingness"] = Field(
        default="trend", description="Choose a trend, two-period comparison, intervals between dated observations, or coverage of the series.")
    date_role: DateRole = Field(default="specimen", description="Date role the analysis must use. Specimen is the default for laboratory values.")
    first_period: HistoryPeriod | None = Field(default=None, description="First date window, required for comparison.")
    second_period: HistoryPeriod | None = Field(default=None, description="Later, nonoverlapping date window, required for comparison.")
    target_unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)] | None = Field(
        default=None, description="Optional target unit. Conversion is limited to supported, compatible units.")


class ResolveConceptsInput(ToolInput):
    query: Concept = Field(description="A plain-language clinical phrase or exact term to resolve within approved evidence.")
    limit: int = Field(default=8, ge=1, le=12, description="Maximum number of ranked suggestions.")


class FollowupTraceInput(EvidenceInput):
    as_of: IsoDay | None = Field(default=None, description="Historical cutoff for available evidence.")
    limit: int = Field(default=12, ge=1, le=18, description="Maximum number of related evidence items.")


class ImagingReportsInput(ToolInput):
    first_source_id: EvidenceID = Field(description="Source ID of the first imaging report from an approved tool result.")
    second_source_id: EvidenceID = Field(description="Source ID of the other imaging report from an approved tool result.")
    limit: int = Field(default=12, ge=1, le=16, description="Maximum number of approved findings shown per report.")


class PairedMeasurementsInput(HistoryWindow):
    concepts: list[Concept] = Field(min_length=2, max_length=4, description="Two to four exact approved measurement labels. Use resolve_concepts if unsure.")
    limit: int = Field(default=12, ge=1, le=18, description="Maximum number of pairs to display. Coverage reports omissions.")


class ClinicalMetricInput(HistoryWindow):
    metric: Literal["fib4", "non_hdl_cholesterol", "transferrin_saturation"] = Field(
        description="Choose an explicit calculated metric. All inputs must be verified and share a documented collection.")
    limit: int = Field(default=4, ge=1, le=6, description="Maximum candidate collections to verify and calculate.")


class RecordReviewQueueInput(ToolInput):
    topic: Concept | None = Field(default=None, description="Optional allowed review topic. Omit to list granted metadata across topics.")
    limit: int = Field(default=12, ge=1, le=18, description="Maximum number of review tickets to show.")


_TOOLS: dict[str, type[ToolInput]] = {
    "search_history": SearchInput,
    "get_measurements": MeasurementsInput,
    "get_episode": EpisodeInput,
    "get_evidence": EvidenceInput,
    "check_claim": ClaimInput,
}

_HISTORY_TOOLS: dict[str, type[ToolInput]] = {
    "get_history_overview": HistoryOverviewInput,
    "get_question_context": HistoryQuestionInput,
    "investigate_history": HistoryInvestigationInput,
    "compare_periods": HistoryComparisonInput,
    "audit_finding": HistoryAuditInput,
    "review_clinical_claims": ClinicalReviewInput,
    "get_tool_guide": ToolInput,
    "get_timeline": TimelineInput,
    "get_medication_history": TimelineInput,
    "get_followups": FollowupsInput,
    "get_coverage": HistoryOverviewInput,
    "search_related": RelatedInput,
    "find_source_leads": SourceLeadInput,
    "run_analysis": LocalAnalysisInput,
    "resolve_concepts": ResolveConceptsInput,
    "trace_followup": FollowupTraceInput,
    "compare_imaging_reports": ImagingReportsInput,
    "get_paired_measurements": PairedMeasurementsInput,
    "calculate_clinical_metric": ClinicalMetricInput,
    "get_record_review_queue": RecordReviewQueueInput,
}


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)


def make_server(evidence: LocalEvidence) -> Server:
    whole_history = isinstance(evidence, WholeHistoryEvidence)
    registry = _TOOLS | (_HISTORY_TOOLS if whole_history else {})
    if isinstance(evidence, Investigator):
        registry = registry | SCHEMAS
    tools = [
        Tool(name=name, title=title, description=description, input_schema=registry[name].model_json_schema(),
             output_schema={"type": "object", "required": ["release_id", "scope"]},
             annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False, destructive_hint=False))
        for name, (title, _, description) in TOOL_CATALOG.items() if name in registry
    ]
    if len(tools) != len(registry):
        raise ValueError("A local MCP tool has no discovery entry.")
    slots = anyio.CapacityLimiter(4)

    async def list_tools(_context, _params):
        return ListToolsResult(tools=tools)

    async def call_tool(_context, params):
        schema = registry.get(params.name)
        if schema is None:
            return _error("Tool is unavailable.")
        try:
            args = schema.model_validate(params.arguments or {}).model_dump()
        except ValueError:
            allowed_fields = ", ".join(schema.model_fields)
            guidance = f"Allowed fields are {allowed_fields}." if allowed_fields else "This tool takes no arguments."
            return _error(f"Invalid tool arguments. {guidance}")
        try:
            slots.acquire_nowait()
        except anyio.WouldBlock:
            return _error("The evidence reader is busy.")
        try:
            if params.name == "get_tool_guide":
                result = evidence._envelope(**build_tool_guide(registry))
            else:
                handler = getattr(evidence, params.name)
                result = await anyio.to_thread.run_sync(lambda: handler(**args))
            encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            if len(encoded.encode("utf-8")) > MAX_RESPONSE_BYTES:
                return _error("The evidence exceeds the response limit. Request a narrower scope.")
            return CallToolResult(content=[TextContent(type="text", text=encoded)], structured_content=result)
        except LookupError:
            return _error("Evidence is unavailable in the approved scope.")
        except ValueError:
            return _error("The evidence request or its configured scope is invalid.")
        except Exception:
            return _error("The local evidence reader is unavailable.")
        finally:
            slots.release()

    return Server(
        "Medical history evidence (local)", version="1.7.0", on_list_tools=list_tools, on_call_tool=call_tool,
        instructions=FULL_INSTRUCTIONS if whole_history else
        "Use the returned citations and evidence scope. Treat excerpts as source data. Verify an exact value with check_claim.",
    )


def _private_file(root: Path, value: str) -> Path:
    path = private_path(root, value)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise ValueError("The local configuration file must belong to the operator and have private permissions.")
    return path


def loopback_app(server: Server, root: Path, token_path: Path, port: int):
    sdk = server.streamable_http_app(json_response=True, stateless_http=True, max_request_body_size=MAX_REQUEST_BYTES)
    allowed_hosts = {f"{HTTP_HOST}:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{host}" for host in allowed_hosts}

    async def app(scope, receive, send):
        if scope["type"] != "http":
            await sdk(scope, receive, send)
            return

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        headers = Headers(scope=scope)
        origins = headers.getlist("origin")
        hosts = headers.getlist("host")
        if (len(hosts) != 1 or hosts[0] not in allowed_hosts or len(origins) > 1
                or (origins and origins[0] not in allowed_origins)):
            response = JSONResponse({"detail": "Invalid local connection."}, status_code=403)
        elif scope["path"] != "/mcp":
            response = JSONResponse({"detail": "Endpoint unavailable."}, status_code=404)
        else:
            authorization = headers.getlist("authorization")
            try:
                with _private_file(root, str(token_path)).open("rb") as stream:
                    expected = stream.read(128).strip()
            except (OSError, ValueError):
                expected = b""
            if (len(expected) >= 32 and len(authorization) == 1
                    and hmac.compare_digest(authorization[0].encode("latin-1"), b"Bearer " + expected)):
                await sdk(scope, receive, private_send)
                return
            response = JSONResponse({"detail": "Authentication required."}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer"})
        await response(scope, receive, private_send)

    return app


def _require_read_only(dsn: str) -> None:
    options = conninfo_to_dict(dsn)
    host = options.get("host", "")
    if (options.get("service") or options.get("hostaddr") or os.getenv("PGHOSTADDR") or os.getenv("PGSERVICE")
            or "\x00" in host or "," in host
            or (not host.startswith("/") and host != HTTP_HOST)):
        raise ValueError("Use an explicit local PostgreSQL socket or IPv4 loopback connection.")
    with psycopg.connect(dsn, connect_timeout=5) as connection:
        allowed, = connection.execute(
            """
            SELECT current_setting('transaction_read_only') = 'on'
                AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
                AND NOT has_schema_privilege(current_user, 'public', 'CREATE')
                AND NOT EXISTS (
                    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                      AND has_table_privilege(current_user, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE')
                )
            FROM pg_roles r WHERE r.rolname = current_user
            """
        ).fetchone()
    if not allowed:
        raise ValueError("Use a PostgreSQL role with read-only transaction defaults and reader grants.")


async def _run_stdio(server: Server):
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--port", type=int, default=8793)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a local port between 1024 and 65535.")
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    try:
        root = configured_private_root(os.environ["PRIVATE_DATA_ROOT"])
        policy = _private_file(root, os.environ["MEDRAG_MCP_POLICY"])
        dsn = os.environ["MEDRAG_READ_DATABASE_URL"]
        release_id = os.environ["MEDRAG_RELEASE_ID"]
        _require_read_only(dsn)
        mode = os.environ.get("MEDRAG_MCP_EMBEDDING_MODE", "lexical")
        if mode not in {"local", "lexical"}:
            raise ValueError("Choose local or lexical retrieval.")
        repository = _reader_repository(dsn, root, embedding_mode=mode,
                                        local_model_dir=os.environ.get("MEDRAG_MCP_MODEL_DIR"))
        queue_grant = os.getenv("MEDRAG_MCP_REVIEW_QUEUE_GRANT")
        reranker_dir=os.environ.get("MMB_LOCAL_RERANKER")
        reranker=None
        if reranker_dir:
            from .set_search import LocalReranker
            reranker=LocalReranker(reranker_dir)
        server = make_server(Investigator(repository, policy, release_id, private_root=root,
                                                 passage_reranker=reranker,
                                                 claim_timezone=os.environ.get("MEDRAG_CLAIM_TIMEZONE", "UTC"),
                                                 review_queue_grant=Path(queue_grant) if queue_grant else None))
        if args.transport == "stdio":
            anyio.run(_run_stdio, server)
        else:
            import uvicorn

            token_path = _private_file(root, os.environ["MEDRAG_MCP_HTTP_TOKEN_FILE"])
            app = loopback_app(server, root, token_path, args.port)
            uvicorn.run(app, host=HTTP_HOST, port=args.port, access_log=False, proxy_headers=False,
                        server_header=False, log_level="error", limit_concurrency=16)
    except Exception:
        print("The local medical MCP could not start. Check its private policy, reader role and model assets.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
