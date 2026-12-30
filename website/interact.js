"use strict";
const menu=document.querySelector(".menu");
const hideMenu=()=>menu.setAttribute("aria-expanded","false");
menu.onclick=()=>menu.setAttribute("aria-expanded",String(menu.getAttribute("aria-expanded")!=="true"));
document.getElementById("nav").addEventListener("click",hideMenu);
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&menu.getAttribute("aria-expanded")==="true"){hideMenu();menu.focus()}});
"use strict";
const get=id=>document.getElementById(id);
function buttons(type,action){
  let list=[...document.querySelectorAll('[data-'+type+']')];
  for(const b of list)b.addEventListener("click",()=>{
    for(const c of list)c.setAttribute("aria-pressed",String(b===c));
    action(b.dataset[type]);
  });
}
function documentCard(key){
  const april=key==="apr";
  get("doctype").textContent=april?"Laboratory slip":"Comparison report";
  get("dateline").innerHTML=april?'Specimen date <strong>10 April 2026</strong>':'Report printed <strong>18 September 2026</strong>';
  get("source").innerHTML='<span class="evidence">'+(april?"Specimen date: 2026-04-10":"Historical comparison from 2026-04-10")+'</span><div class="measurement"><span>Sample marker</span><b>42</b> fictional units</div><div class="docnote">'+(april?"Unreviewed interpretation: condition suspected":"No new sample recorded for this marker.")+'</div>';
  get("why").textContent=april?"The value is reviewed. The interpretation beneath it is still on hold and cannot be used as a confirmed finding.":"September repeats the April value. The September page records no new sample.";
  get("finding").textContent=april?"One approved measurement.":"One measurement appears twice.";
  get("raw").textContent=EXAMPLE[key];
}
let mode="hybrid",size=2;
function render(){
  const key=mode==="hybrid"?(size===2?"L":"C"):(size===2?"M":"E");
  const test=RUN[key];
  const list=get("passages");
  list.replaceChildren();
  test.passages.forEach(([date,note],index)=>{
    const item=document.createElement("li"),d=document.createElement("time");
    d.dateTime=date;d.textContent=date;
    item.append(d,document.createTextNode(note));list.append(item);
  });
  get("packetlabel").textContent="Selected passages · "+size+" of 11";
  get("selected").textContent=test.selected;
  get("sourcecount").textContent=test.sources?test.sources+" cited sources · complete":"No sources cited · incomplete";
  document.querySelector(".packet").dataset.complete=String(test.sources>0);
  get("description").textContent=key==="L"?"Hybrid search combines keyword and vector rankings. An unrelated follow-up takes the second slot.":key==="C"?"With five slots the June note is visible at rank three. That changes the reader’s answer.":key==="M"?"The original tool route retrieves both relevant records in the first two slots. Reported stopping does not establish when the last dose was taken.":"With five slots both methods surface the necessary evidence and reach the same answer.";
}
function install(platform){
  const work=platform==="win"?String.raw`py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install medical-rag-builder==0.2.0
.\.venv\Scripts\python.exe -m medrag.builder --profile "$HOME\mmb-demo" demo
.\.venv\Scripts\python.exe -m medrag.builder --profile "$HOME\mmb-demo" board`:`python3.12 -m venv .venv
.venv/bin/python -m pip install medical-rag-builder==0.2.0
.venv/bin/medical-memory --profile "$HOME/mmb-demo" demo
.venv/bin/medical-memory --profile "$HOME/mmb-demo" board`;
  get("cmd").textContent=platform==="ai"?"Read START_HERE.md and PRIVACY.md in the project folder. Set up a new isolated Python 3.12 environment and run only the fictional demo and review board. Show me which source supports the value, why the September comparison is held and where the files went. Ask before touching any personal records, connecting an AI client or sending data outside this computer.":work;
  get("copy").textContent=platform==="ai"?"Copy prompt":"Copy commands";get("copied").textContent="";
}
get("copy").onclick=async()=>{
  try{await navigator.clipboard.writeText(get("cmd").textContent);get("copied").textContent="Copied.";}
  catch{const r=document.createRange();r.selectNodeContents(get("cmd"));const s=window.getSelection();s.removeAllRanges();s.addRange(r);get("copied").textContent="Selected. Use Ctrl+C or ⌘C.";}
};
buttons("route",v=>{mode=v;render();});buttons("size",v=>{size=Number(v);render();});
buttons("doc",documentCard);buttons("os",install);
const EXAMPLE={"apr": "FICTIONAL MEDICAL RAG BUILDER DEMONSTRATION\nName: Alex Synthetic\nSpecimen date: 2026-04-10\nSample marker: 42 fictional units\nUnreviewed interpretation: condition suspected\n", "sep": "FICTIONAL MEDICAL RAG BUILDER DEMONSTRATION\nName: Alex Synthetic\nReport printed: 2026-09-18\nHistorical comparison from 2026-04-10: Sample marker: 42 fictional units\nNo new sample recorded for this marker.\n"};
const RUN={"C": {"passages": [["2017-02-13", "Take-home prescription includes naproxen."], ["2017-05-01", "Visit for itching. Follow-up arranged for 2017-11-04."], ["2017-06-06", "Sports clinic asked about naproxen. Stopped, per patient."], ["Date missing", "Loose page of the exercise log. Last line mentions itching."], ["2017-10-26", "exercise log filed. Patient confirms final entry written on 2017-04-23."]], "sources": 2, "selected": "Prescribed 2017-02-13, reported stopping"}, "E": {"passages": [["2017-02-13", "Take-home prescription includes naproxen."], ["2017-06-06", "Sports clinic asked about naproxen. Stopped, per patient."], ["2017-10-26", "exercise log filed. Patient confirms final entry written on 2017-04-23."], ["2017-05-01", "Visit for itching. Follow-up arranged for 2017-11-04."], ["2017-07-11", "knee MRI scheduling record. Cancelled without testing."]], "sources": 2, "selected": "Prescribed 2017-02-13, reported stopping"}, "L": {"passages": [["2017-02-13", "Take-home prescription includes naproxen."], ["2017-05-01", "Visit for itching. Follow-up arranged for 2017-11-04."]], "sources": 0, "selected": "Order or later use not established"}, "M": {"passages": [["2017-02-13", "Take-home prescription includes naproxen."], ["2017-06-06", "Sports clinic asked about naproxen. Stopped, per patient."]], "sources": 2, "selected": "Prescribed 2017-02-13, reported stopping"}};
render();documentCard("sep");install("win");

const svgNS="http://www.w3.org/2000/svg";
function shape(tag,attrs){const n=document.createElementNS(svgNS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n}
const moveRows=[{"day": "2024-02-03", "text": "Unassisted morning distance 100 m", "amount": 100}, {"day": "2024-02-07", "text": "Unassisted morning distance 110 m", "amount": 110}, {"day": "2024-02-08", "text": "Assisted afternoon distance 130 m", "amount": 130}, {"day": "2024-02-12", "text": "Unassisted morning distance 120 m", "amount": 120}, {"day": "2024-02-15", "text": "Unassisted morning distance 140 m", "amount": 140}, {"day": "2024-02-15", "text": "Unassisted morning distance 135 m", "amount": 135}, {"day": "2024-02-16", "text": "Unassisted morning distance 145 m", "amount": 145}];
function chart(which){
 const months={3:75,7:219,8:255,12:399,15:507,16:550};
 const descriptions={
 all:["Seven readings, six days","Two walks on February 15 have different values. There is also an assisted walk on February 8."],
 solo:["Six unassisted walks","The 130 m reading on February 8 needed assistance. The 120 m walk on the day the course started has no known order relative to the start."],
 near:["110 m before · 135 m and 140 m after","The nearest qualifying days were February 7 and 15. Keep both later readings. These records alone cannot tell us what caused the change."]
 };
 get("readingTitle").textContent=descriptions[which][0];get("reading").textContent=descriptions[which][1];
 get("walks").replaceChildren();get("marks").replaceChildren();
 for(const row of moveRows){
  const d=Number(row.day.slice(-2)),x=months[d],y=216-(row.amount-100)*4.1;
  const active=which==="all"||(which==="solo"?row.text.startsWith("Unassisted"):(d===7||d===15));
  const color=active?"#008254":"#bbd5cb";
  let marker=shape("circle",{cx:x,cy:y,r:active?7.4:5,fill:active?color:"#fff",stroke:active?"#fff":color,"stroke-width":2});
  const hint=shape("title",{});hint.textContent=row.day+" · "+row.text;marker.append(hint);get("marks").append(marker);
  let line=document.createElement("p"),day=document.createElement("b");line.className=active?"active":"";
  day.textContent="Feb "+d;line.append(day,document.createTextNode(row.text+(active?"":" · excluded")));get("walks").append(line)
 }
}
const paths={
 event:[["find_evidence_set","Find the visit and open the record to confirm the event date."],["get_event_neighbors","Look on both sides of the visit. Keep every reading tied on the nearest qualifying day."],["review_clinical_claims","Check the proposed dates, values, units and citations."]],
 history:[["get_history_overview","Check what was approved and what remains outside the review."],["get_history_map","Find all labels and count entries with uncertain dates."],["get_record_series","Read every matching page, including entries a short search could miss."]],
 medicine:[["get_medication_history","Separate the original order from later reports of use."],["get_evidence","Read the exact wording, including any report of stopping."],["audit_finding","Check for other records that contradict the proposed answer."]],
 verify:[["get_measurements","Choose the sample date and the reported unit."],["get_evidence","Inspect the quoted line, source page and reading version."],["review_clinical_claims","Withhold a claim if the result, date or source cannot be verified."]]
};
function toolRoute(name){
 const list=get("steps");list.replaceChildren();
 for(const [tool,desc] of paths[name]){let li=document.createElement("li"),n=document.createElement("code");n.textContent=tool;li.append(n,document.createTextNode(desc));list.append(li)}
}
for(const [name,n] of [["Dense search",47],["New MCP search",46],["New search with reranking",45],["Hybrid search",42],["Keyword search",31],["Earlier MCP route",27]]){
 const row=document.createElement("div"),v=document.createElement("span"),hot=name==="New MCP search";
 v.textContent=n+" / 60";let svg=shape("svg",{viewBox:"0 0 600 9",preserveAspectRatio:"none","aria-hidden":"true"});
 svg.append(shape("rect",{width:600,height:9,fill:"#edf5f1"}),shape("rect",{width:n*10,height:9,rx:4,fill:hot?"#008254":"#739f8e"}));
 row.className=hot?"hot":"";row.append(document.createTextNode(name),v,svg);get("bars").append(row)
}
buttons("filter",chart);buttons("task",toolRoute);chart("all");toolRoute("event");
