"""Additional analysis tools. No operator file access or writable operations."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from .sequence import neighbors, overview_index, series
from .set_search import PacketRanker, packet
from .whole_history import WholeHistoryEvidence

Term=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=128)]
Name=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=256)]
Day=Annotated[str,StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class Request(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    as_of: Day|None=Field(default=None,description="Historical cutoff. Excludes findings without a known report availability date.")
    cursor: Annotated[str,StringConstraints(min_length=1,max_length=1024)]|None=Field(default=None,description="Continue using next_cursor and unchanged filters.")
    limit:int=Field(default=10,ge=1,le=25)


class Index(Request):
    date_from:Day|None=None
    date_to:Day|None=None


class Leads(Index):
    question:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=800)]
    subjects:list[Name]=Field(default_factory=list,max_length=4,description="Optional distinct search facets. Include each part of the question if automatic grouping is inadequate.")
    rerank:bool=Field(default=False,description="Request an optional second pass only if the operator has configured local reranking.")
    limit:int=Field(default=5,ge=1,le=12)


class Selection(Request):
    concepts:list[Name]=Field(min_length=1,max_length=8,description="Exact reviewed labels as returned by get_history_map. No implicit alias expansion.")
    require_terms:list[Term]=Field(default_factory=list,max_length=8,description="All phrases must occur in the approved excerpt. Whitespace and case are normalized.")
    exclude_terms:list[Term]=Field(default_factory=list,max_length=8,description="Omit excerpts containing any of these complete phrases. Cannot interpret negation.")
    statuses:list[Term]=Field(default_factory=list,max_length=8,description="Optional exact recorded status labels.")
    unit:Term|None=Field(default=None,description="Require the literal recorded unit, preserving case and scale.")
    date_role:Literal["specimen","event","result","consultation","report","historical","start","stop"]|None=None
    include_text:bool=Field(default=True,description="Return only approved exact excerpts alongside source IDs. False returns metadata and measurements only.")


class Series(Selection):
    date_from:Day|None=None
    date_to:Day|None=None


class Neighbors(Selection):
    anchor_id:Annotated[str,StringConstraints(min_length=1,max_length=1024)]=Field(description="One reviewed exact-day clinical assertion ID. Confirm its event first.")
    days_each_side:int=Field(default=1,ge=1,le=12,description="Count of distinct qualifying observation days on each side, not elapsed days. Same-day ties retained.")


SCHEMAS={"get_history_map":Index,"find_evidence_set":Leads,"get_record_series":Series,"get_event_neighbors":Neighbors}


class Investigator(WholeHistoryEvidence):
    def __init__(self,*args,passage_reranker=None,**kwargs):
        super().__init__(*args,**kwargs)
        # Never use a third-party query callback for these tools.
        from .offline_embeddings import LocalEmbeddings
        encoder=getattr(self.repository,"query_embedder",None)
        self.packet_ranker=PacketRanker(encoder if isinstance(encoder,LocalEmbeddings) else None,passage_reranker)

    def get_history_map(self,**args):
        snapshot=self._snapshot()
        return self._finish(snapshot,overview_index(snapshot,**args))

    def get_record_series(self,**args):
        snapshot=self._snapshot()
        return self._finish(snapshot,series(snapshot,**args))

    def get_event_neighbors(self,**args):
        snapshot=self._snapshot()
        return self._finish(snapshot,neighbors(snapshot,**args))

    def find_evidence_set(self,**args):
        snapshot=self._snapshot()
        result=packet(snapshot,self.packet_ranker,**args)
        result["reranker_available"]=self.packet_ranker.reranker is not None
        return self._finish(snapshot,result)
