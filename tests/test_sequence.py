from types import SimpleNamespace
from datetime import date
import json
import pytest
from medrag.sequence import neighbors, overview_index, series
from medrag.set_search import PacketRanker, packet
from medrag.investigator import Neighbors, Selection, Leads
from medrag.local_mcp import MAX_RESPONSE_BYTES
from medrag.builder_profile import (Profile,add_document,identity_decision,make_draft,BuilderError,
                                     review_assertion,review_fields)
from medrag.builder_release import release_payload


def entry(a,when,quote,label="grip",role="event",reported=None,precision="day",unit="kg"):
    def d(kind,dt):return dict(role=kind,start_date=dt,end_date=dt,precision=precision)
    dates=[d(role,when)] if when else []
    if reported:dates.append(d("report",reported))
    return dict(assertion_id=a,source_id="s"+a,reading_id="r"+a,revision=1,kind="observation",
                status="reported",concept=label,excerpt=quote,dates=dates,raw_unit=unit,field_confidence="0.7")


def snap(rows):
    return SimpleNamespace(rows=rows,snapshot_id="seed",literal_dates={r["assertion_id"]:{
        (x["role"],x["start_date"],x["end_date"]) for x in r["dates"]} for r in rows})


@pytest.fixture
def example():
    return snap([entry("zero","2024-01-01","right at home"),
        entry("a","2024-01-04","right at home","grip",reported="2024-01-05"),
        entry("b","2024-01-04","right at home repeat"),
        entry("c","2024-01-05","left at home"), entry("d","2024-01-06","right at home assisted"),
        entry("pivot","2024-01-08","started therapy","therapy",reported="2024-01-08"),
        entry("same","2024-01-08","right at home"),
        entry("hx","2024-01-09","right at home","grip","historical"),
        entry("pr","2024-01-09","right at home","grip","report"),
        entry("e","2024-01-12","right at home",reported="2024-02-04"),
        entry("f","2024-01-13","right at home"),entry("u",None,"right at home")])


def test_nearby_retain_ties_omit_incompatible_and_same_day_order(example):
    kw=dict(anchor_id="pivot",concepts=["grip"],require_terms=["RIGHT","at home"],exclude_terms=["assisted"],limit=2)
    first=neighbors(example,**kw)
    assert (first["nearest_before_days"],first["nearest_after_days"])==(4,4)
    assert [r["assertion_id"] for r in first["items"]]==["a","b"]
    assert [r["same_day_matches"] for r in first["items"]]==[2,2]
    following=neighbors(example,cursor=first["next_cursor"],**kw)
    assert [r["side"] for r in following["items"]]==["same_day","after"]
    assert not following["more"]
    assert following["other_exclusions"]["no_exact_nonhistorical_clinical_day"]==3
    with pytest.raises(ValueError):
        neighbors(example,cursor=first["next_cursor"],**dict(kw,require_terms=["left"]))
    example.snapshot_id="different"
    with pytest.raises(ValueError):neighbors(example,cursor=first["next_cursor"],**kw)


def test_no_unbound_or_historical_anchor(example):
    with pytest.raises(LookupError):neighbors(example,"missing",concepts=["grip"])
    for a in ["hx","pr","u"]:
        with pytest.raises(ValueError):neighbors(example,a,concepts=["grip"])
    example.literal_dates["pivot"]=set()
    with pytest.raises(ValueError):neighbors(example,"pivot",concepts=["grip"])


def test_report_availability_and_calendar_scope(example):
    o=series(example,concepts=["grip"],as_of="2024-01-07")
    assert [x["assertion_id"] for x in o["items"]]==["a"]
    assert o["time_exclusions"]["availability_unknown"]>0
    assert series(example,concepts=["grip"],date_from="2024-01-11")["eligible"]==2
    with pytest.raises(LookupError):neighbors(example,"pivot",as_of="2024-01-07",concepts=["grip"])
    assert neighbors(example,"pivot",as_of="2024-01-31",concepts=["grip"])["nearest_after_days"] is None
    with pytest.raises(ValueError):overview_index(example,date_from="2024-02-30")
    m=overview_index(example,as_of="2024-01-10")
    assert m["findings_in_view"]==3  # a and pivot plus the issued report-only row
    assert sum(x["clinical_days"] for x in m["items"])==2
    assert sum(x["other_date_basis_or_uncertain"] for x in m["items"])==1
    with pytest.raises(ValueError):series(example,concepts=["grip"],date_from="2024-03-01",date_to="2024-01-01")


def test_map_and_units(example):
    m=overview_index(example,limit=1)
    assert m["eligible"]==2 and m["more"]
    assert m["items"][0]["findings"]==11 and m["items"][0]["other_date_basis_or_uncertain"]==3
    assert series(example,concepts=["GRIP"],unit="Kg")["eligible"]==0
    assert series(example,concepts=["grip"],require_terms=["assist"])["eligible"]==0
    o=series(example,concepts=["grip"],statuses=["reported"],include_text=False)
    assert "excerpt" not in o["items"][0]
    assert o["items"][0]["field_confidence"]=="0.7"


def test_leads_lexical_and_quarantined_window(example):
    r=PacketRanker()
    a=packet(example,r,"When was therapy started?",limit=1)
    assert a["items"][0]["assertion_id"]=="pivot"
    assert not a["selection_is_exhaustive"] and "local_bge_cosine" not in a["ranking"]["modes"]
    with pytest.raises(ValueError):packet(example,r,"Which grip test?",cursor=a["next_cursor"])
    with pytest.raises(ValueError):packet(example,r,"Question?",rerank=True)
    b=packet(example,r,"What was the right at home grip?",as_of="2024-01-07")
    assert [x["assertion_id"] for x in b["items"]]==["a"]


def test_byte_budget_resumes_and_does_not_drop_rows():
    rows=[entry(f"{i:03}","2020-01-01","文"*798) for i in range(65)]
    data=snap(rows)
    args=dict(concepts=["grip"],limit=25)
    ids=[]
    while True:
        outcome=series(data,**args)
        assert len(json.dumps(outcome,ensure_ascii=False).encode())<MAX_RESPONSE_BYTES
        ids.extend(r["assertion_id"] for r in outcome["items"])
        if not outcome["more"]:break
        args["cursor"]=outcome["next_cursor"]
    assert ids==[r["assertion_id"] for r in rows]


def test_filters_are_bounded():
    with pytest.raises(ValueError):Neighbors.model_validate(dict(anchor_id="a",concepts=[],days_each_side=0))
    with pytest.raises(ValueError):Selection.model_validate(dict(concepts=["a"],require_terms=[" "]))
    with pytest.raises(ValueError):Leads.model_validate(dict(question="test",limit=30))
    with pytest.raises(ValueError):Leads.model_validate(dict(question="test",file="file"))


def test_distinct_report_and_specimen_dates(tmp_path):
    p=Profile.create(tmp_path/"profile","FICTIONAL")
    with p.state(write=True) as state:
        doc,_=add_document(p,state,"chart.txt",b"Sample 2020-01-01\nMarker 12 units\nReported 2020-01-15")
        page=doc["pages"][0]
        identity_decision(p,doc,page,decision="patient",reviewer="operator",basis="fictional",checked_original=True)
        kw=dict(concept="marker",kind="observation",status="reported",excerpt="Marker 12 units",raw_date="2020-01-01")
        with pytest.raises(BuilderError):make_draft(state,doc,page,**kw,report_day="2019-01-02")
        with pytest.raises(BuilderError):make_draft(state,doc,page,**kw,report_day="2020-01-01")
        with pytest.raises(BuilderError):make_draft(state,doc,page,**kw,report_day="2020-01-01",date_excerpt="Sample 2020-01-01")
        draft=make_draft(state,doc,page,**kw,report_day="2020-01-15")
        fields=set(review_fields(draft["revisions"][0]))
        assert "report_day" in fields
        with pytest.raises(BuilderError):
            review_assertion(p,state,draft,decision="approve",reviewer="test",confirmed=fields-{"report_day"},checked_original=True)
        review_assertion(p,state,draft,decision="approve",reviewer="test",confirmed=fields,checked_original=True)
        manifest,_=release_payload(p,state)
        view=snap(manifest["assertions"])
        assert series(view,concepts=["marker"],as_of="2020-01-14")["eligible"]==0
        assert series(view,concepts=["marker"],as_of="2020-01-15")["eligible"]==1
