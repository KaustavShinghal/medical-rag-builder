"""Read-only, offline HTML inventory for the person doing the review."""
from collections import defaultdict
from html import escape
import os
from pathlib import Path
from .builder_profile import current_approved, identity_current, digest, packed, BuilderError

HEAD = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Private review • Medical RAG Builder</title>
<style>body{background:#f6f6ef;margin:auto;padding:3rem 5%;max-width:960px;font:17px/1.55 system-ui;color:#193b38}
small,b{color:#165f57}h1{font:normal 2.6rem Georgia;margin:.4em 0}article{margin:1em 0;background:white;border:1px solid #c8d4cd;border-radius:12px;padding:1.25rem;break-inside:avoid;overflow-wrap:anywhere}
h2{font-size:1.12em;margin:0}summary,label{cursor:pointer}pre,code{white-space:pre-wrap;font:14px/1.5 monospace;overflow-wrap:anywhere}
section{border-top:1px solid #ccc;padding:.8em 0}blockquote{border-left:3px solid #218779;padding-left:1em;margin:.6em 0}
.held{color:#974100}#filter:checked~article.done{display:none}details{margin:.7em 0}input{accent-color:#14675c}
@media print{body{padding:0;background:white}input,label{display:none}}</style>
<body><small>PRIVATE &nbsp; / &nbsp; LOCAL REVIEW COPY</small><h1>Page review</h1>
<p>This snapshot includes held material. Keep it private. Compare each reading with its original before reviewing fields.
The checkboxes and disclosure controls here never approve anything. Use the operator commands for decisions.</p>"""


def board(profile, state):
    fields=defaultdict(list)
    checked=set()
    good=0
    for entry in state["assertions"]:
        accepted=current_approved(profile,state,entry,checked)
        good+=int(accepted)
        revision=entry["revisions"][-1]
        content=revision["content"]
        fields[content["source_id"]].append((accepted,entry["assertion_id"],revision))
    total=sum(len(doc["pages"]) for doc in state["documents"])
    parts=[HEAD, f"<p><b>{total} pages &nbsp; / &nbsp; {good} approved fields &nbsp; / &nbsp; "
           f"{len(state['assertions'])-good} held fields</b></p>",
           '<input type="checkbox" id="filter"><label for="filter"> Show pages needing review only</label>']
    for doc in state["documents"]:
        profile.check_original(doc["sha256"])
        for page in doc["pages"]:
            key=page["source_id"]
            entries=fields[key]
            clear=identity_current(page) and entries and all(ok for ok,_,_ in entries)
            tag="Approved fields" if clear else "Review needed"
            reader=page["readings"][-1] if page["readings"] else None
            parts.extend([f'<article class="{"done" if clear else "pending"}"><small>{tag} • {escape(doc["preview_state"])}</small>',
                f'<h2>{escape(doc["filename"])} &nbsp; / &nbsp; p. {page["number"]}</h2>',
                f'<code>{escape(key)}</code>'])
            if doc["possible_duplicates"]:parts.append('<p class="held">Possible duplicate. Compare both originals and dates.</p>')
            if not identity_current(page):parts.append('<p class="held">Attribution is on hold for this reading.</p>')
            if reader:
                parts.append(f'<details><summary>Open reading • revision {len(page["readings"])}</summary><pre>{escape(reader["text"])}</pre></details>')
            else:parts.append('<p>Reading unavailable. Check the source before adding a transcription.</p>')
            for ok,aid,revision in entries:
                v=revision["content"]
                dates=", ".join(str(x["role"])+" "+str(x.get("raw_date") or "unknown") for x in v["dates"])
                parts.extend(['<section>', '<b>Approved</b>' if ok else '<b class="held">Withheld</b>',
                            f' · {escape(v["concept"])} · {escape(v["status"])} · {escape(dates or "undated")}',
                            f'<blockquote>{escape(v["excerpt"])}</blockquote><code>{escape(aid)} · v{revision["revision"]}</code>'])
                for k in ("field_confidence","uncertainty"):
                    if v.get(k) is not None:parts.append(f'<p>{escape(k.replace("_"," "))} · {escape(str(v[k]))}</p>')
                parts.append("</section>")
            parts.append("</article>")
    blob=("\n".join(parts)+"</body></html>").encode()
    path=profile.root/("review-"+digest(blob)[:20]+".html")
    if path.exists() or path.is_symlink():
        if path.is_symlink() or not path.is_file() or path.read_bytes()!=blob:
            raise BuilderError("Existing review snapshot differs. Inspect it privately.")
    else:
        with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,"O_BINARY",0),0o600),"wb") as f:f.write(blob)
    return {"private_review_file":str(path),"pages":total,"approved":good,
            "warning":"Includes held pages. This is a static local copy. Regenerate after edits and protect prior snapshots."}
