"""Find a small, auditable reading set across a reviewed snapshot.

No remote model or stored transcript is used. Only the exact currently granted
excerpts enter the local rankers. Nothing learned here is a clinical finding.
"""
from __future__ import annotations
from collections import Counter
import hashlib
import math
from pathlib import Path
import re
import threading
from .sequence import key, item, scoped_rows, paginate

STOP=set("""a an the i me my you your we our their patient in on to of at was were been being am is are be
have had has do does did for after before from and or also that this these then with its as most there it what when which
how where who why all every following give list record records recorded reading readings values results result value each
dated about time times between at around show find any first last before after earlier later date dates""".split())
SPLIT=re.compile(r'(?:[;?]|\s+(?:and|versus|as well as|along with|compared with)\s+)',re.I)
CHRONO=re.compile(r'\b(?:before|after|either side|previous|nearest|surrounding|following|prior|next|subsequent)\b',re.I)
MONTH_NUMBERS="january february march april may june july august september october november december".split()
MONTH={v:i for i,m in enumerate(MONTH_NUMBERS,1) for v in (m,m[:3])}
PINS={"model.onnx":"15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b",
      "tokenizer.json":"9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e"}


def words(t):
    tokens=re.findall(r"[^\W_]+",key(t))
    return {w[:-1] if len(w)>4 and w.endswith("s") and not w.endswith(("us","ss","is")) else w
            for w in tokens if w not in STOP and w not in MONTH and len(w)>1}


def calendar_score(query,pair):
    # Soft signals only. A month mentioned in a question may refer to another event.
    q=key(query)
    day=(pair[1]["date"] or {}).get("start_date")
    if not day:return 0
    months={MONTH[t] for t in re.findall("[a-z]+",q) if t in MONTH}
    years=set(re.findall(r"\b(?:19|20)\d\d\b",q))
    score=0.
    if months:score+=.13 if int(day[5:7]) in months else -.02
    if years:score+=.11 if day[:4] in years else -.02
    if day in q:score+=.28
    return score


def doc_text(pair):
    row,sc=pair
    when=(sc["date"] or {}).get("start_date")
    label=row["concept"] or ""
    literal=row["excerpt"]
    prefix=""
    if when:
        prefix=f"{when} {MONTH_NUMBERS[int(when[5:7])-1]} {when[:4]}. "
    if key(label) not in key(literal):prefix+=label+". "
    return prefix+literal


def lexical(query,pairs):
    q=words(query)
    texts=[words(row["excerpt"]) | words(row.get("concept")) for row,_ in pairs]
    df=Counter(w for ts in texts for w in q.intersection(ts))
    weights={w:1+math.log((len(texts)+1)/(df[w]+1)) for w in sorted(q)}
    denom=sum(weights.values()) or 1.
    out=[]
    for ts,(row,sc) in zip(texts,pairs):
        overlap=sum(weights[w] for w in sorted(q & ts))/denom
        label=words(row.get("concept"))
        bonus=.10 if label and label<=q else 0.
        out.append(overlap+bonus)
    return out


class LocalReranker:
    """Optional fully offline cross-encoder. No remote or custom model code."""
    def __init__(self,folder):
        import numpy as np
        from tokenizers import Tokenizer
        import onnxruntime as ort
        path=Path(folder)
        if not path.is_absolute() or path.resolve()!=path:raise ValueError("Use an absolute regular model directory.")
        for name,sha in PINS.items():
            p=path/name
            if not p.is_file() or p.is_symlink():raise ValueError("Missing pinned reranker assets.")
            with p.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=sha:raise ValueError("Reranker hash mismatch.")
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=3
        opts.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
        self.tok=Tokenizer.from_file(str(path/"tokenizer.json"))
        pad=self.tok.token_to_id("<pad>")
        if pad is None:raise ValueError("Missing tokenizer padding token.")
        self.tok.enable_padding(pad_id=pad,pad_token="<pad>")
        self.tok.enable_truncation(512)
        self.np=np

    def score(self,q,docs):
        result=[]
        clipped=0
        for start in range(0,len(docs),6):
            enc=self.tok.encode_batch([(q,x) for x in docs[start:start+6]])
            clipped+=sum(bool(e.overflowing) for e in enc)
            data={k:self.np.array([getattr(x,v) for x in enc],dtype="int64")
                  for k,v in (("input_ids","ids"),("attention_mask","attention_mask"))}
            result.extend(self.session.run(["logits"],data)[0][:,0].tolist())
        if len(result)!=len(docs) or not all(map(math.isfinite,result)):raise ValueError("Invalid reranker results.")
        return result,clipped


class PacketRanker:
    """Cache one release's derived coordinates in memory for this one reader."""
    def __init__(self,encoder=None,reranker=None):
        self.encoder=encoder
        self.reranker=reranker
        self.lock=threading.Lock()
        self.bound=None
        self.vectors={}

    def _scores(self,snapshot,query,pairs,parts):
        modes=["weighted_literal_overlap","calendar_hints"]
        prompts=[query]+parts
        matrix=[]
        missing=0
        if self.bound!=snapshot.snapshot_id:
            self.vectors={}
            self.bound=snapshot.snapshot_id
        if self.encoder is not None and pairs:
            import numpy as np
            from .offline_embeddings import QUERY_PREFIX, MODEL_TOKEN_LIMIT
            todo=[p for p in pairs if p[0]["assertion_id"] not in self.vectors]
            # Bound peak inference memory, particularly for long multilingual excerpts.
            for start in range(0,len(todo),16):
                batch=todo[start:start+16]
                texts=[doc_text(p) for p in batch]
                valid=[i for i,d in enumerate(texts) if len(self.encoder.tokenizer.encode(d).ids)<=MODEL_TOKEN_LIMIT]
                for idx,vec in zip(valid,self.encoder.embed([texts[i] for i in valid]),strict=True):
                    self.vectors[batch[idx][0]["assertion_id"]]=np.asarray(vec[:384],dtype="float32")
                missing+=len(batch)-len(valid)
            if not missing and all(len(self.encoder.tokenizer.encode(QUERY_PREFIX+p).ids)<=MODEL_TOKEN_LIMIT for p in prompts):
                qv=np.asarray(self.encoder.embed([QUERY_PREFIX+p for p in prompts]),dtype="float32")[:,:384]
                dv=np.stack([self.vectors[p[0]["assertion_id"]] for p in pairs])
                matrix=(qv@dv.T).tolist()
                modes.append("local_bge_cosine")
        stages=[]
        for j,prompt in enumerate(prompts):
            lex=lexical(prompt,pairs)
            raw=matrix[j] if matrix else []
            base=min(raw,default=0)
            span=max(.08,max(raw,default=0)-base)
            scores=[(.68*(raw[i]-base)/span+.32*l if raw else l)+calendar_score(prompt,p)
                    for i,(p,l) in enumerate(zip(pairs,lex))]
            stages.append(scores)
        return stages,modes,missing

    def rank(self,snapshot,question,pairs,rerank,subjects):
        q=" ".join(question.split())
        if not q:raise ValueError("Provide a question.")
        if rerank and self.reranker is None:raise ValueError("No offline reranker configured.")
        if not pairs:return [],{"modes":[],"reranked":0,"facets":0}
        parts=subjects or [s.strip(" ,.") for s in SPLIT.split(q) if len(words(s))>=2]
        if not subjects and len(parts)<2:parts=[]
        parts=list(dict.fromkeys(parts))[:4]
        with self.lock:
            stages,modes,missing=self._scores(snapshot,q,pairs,parts)
            scores=stages[0][:]
            for i in range(len(pairs)):
                if parts:scores[i]=.62*scores[i]+.38*max(row[i] for row in stages[1:])
            def ties(i):
                r=pairs[i][0]
                return (hashlib.sha256(r["excerpt"].encode()).hexdigest(), r["assertion_id"])
            ids=sorted(range(len(pairs)),key=lambda i:(-scores[i],ties(i)))
            checked,clipped=0,0
            if rerank:
                selected=ids[:24]
                values,clipped=self.reranker.score(q,[doc_text(pairs[i]) for i in selected])
                low=min(values)
                width=max(1.,max(values)-low)
                for i,v in zip(selected,values):
                    scores[i]=.48*scores[i]+.52*(v-low)/width
                ids=sorted(selected,key=lambda i:(-scores[i],ties(i)))+ids[len(selected):]
                modes.append("local_bge_cross_encoder")
                checked=len(selected)
            # Give an independent part of the question a place before repeated matches.
            top=[]
            if parts:
                for stage in stages[1:]:
                    candidate=max(ids[:24],key=lambda i:.80*stage[i]+.20*scores[i])
                    if candidate not in top:top.append(candidate)
                modes.append("clause_coverage")
            order=top+[i for i in ids if i not in top]
            signals={"modes":modes,"reranked":checked,"reranker_truncated_pairs":clipped,
                     "facets":len(parts),"embedding_length_exclusions":missing}
            return [pairs[i] for i in order],signals


def packet(snapshot,ranker,question,subjects=None,rerank=False,limit=5,cursor=None,**window):
    view,filtered=scoped_rows(snapshot,**window)
    ranked,signals=ranker.rank(snapshot,question,view,rerank,subjects)
    params=[question,subjects,rerank,window,signals["modes"]]
    rows=[item(r,s) for r,s in ranked]
    page=paginate(rows,snapshot,"packet",params,limit,cursor)
    result={**page,"ranking":signals,"time_exclusions":filtered,
            "selection_is_exhaustive":len(page["items"])==len(rows),
            "limits":"Use as leads. Ranking is not confidence. The packet may include unrelated, undated or historical items. Check each date, status and original before a consequential claim."}
    if CHRONO.search(question):
        result["next"]="Identify the exact reference event. Call get_event_neighbors for a specific label and qualifiers. Inspect dates outside this page."
    else:
        result["next"]="For a series use get_record_series with exact reviewed labels. For multiple topics repeat per topic. Follow all cursors before claiming coverage."
    return result
