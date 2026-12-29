const $=id=>document.getElementById(id);
const methods={
 R:["New MCP search","Balances words, dates and similarity in meaning. Several parts of a question can each contribute a result."],
 E:["Earlier MCP route","Starts with groups of related terms, then adds investigation results when fewer than five sources appear."],
 C:["Hybrid search","Combines rank positions from keyword and dense search. A shared word can move an unrelated note up the list."],
 B:["Dense search","Looks for similarity in meaning between the question and the original passage."],
 A:["Keyword search","Finds records containing query terms. It can return fewer than five matches."],
 X:["Search + reranking","A larger local model reads the question alongside each candidate. It helped some questions and missed others."]
};
const labels={multi_topic:"Multiple topics",before_after:"Before and after",filtered_sequence:"Filtered sequence",routine:"Direct lookup",paraphrase:"Indirect wording"};
let entries=DATA.questions, filtered=entries, pos=0, method="R", timeline=false;
const complete=(q,m)=>q.need.every(i=>q.ranks[m].includes(i));
const group=q=>complete(q,"R")?(complete(q,"E")?"both":"gain"):(complete(q,"E")?"loss":"none");
function el(tag,s,cls){const n=document.createElement(tag);n.textContent=s;if(cls)n.className=cls;return n}
for(const [id,[name]] of Object.entries(methods)){
 const b=el("button","","method");b.id="arm"+id;
 const bar=el("meter","");bar.setAttribute("aria-hidden","true");
 b.append(el("strong",name),el("span",""),bar);b.onclick=()=>{method=id;draw()};$("methods").append(b);
}
function filter(){
 filtered=entries.filter(q=>($("needed").value==="any"||q.need.length===Number($("needed").value))&&($("type").value==="any"||q.task===$("type").value)&&($("which").value==="any"||group(q)===$("which").value));
 pos=0;draw()
}
function draw(){
 const q=filtered[pos];$("grid").hidden=!q;$("pos").textContent=q?(pos+1)+" of "+filtered.length:"0 of 0";
 $("prev").disabled=$("next").disabled=filtered.length<2;
 if(!q){$("identity").textContent="No matching examples";$("question").textContent="Try a different combination of filters.";return}
 $("identity").textContent="Fictional history "+q.profile+"   /   "+labels[q.task];
 $("question").textContent=q.text;$("rationale").textContent=q.why;
 for(const id of Object.keys(methods)){
  let b=$("arm"+id),n=filtered.filter(q=>complete(q,id)).length;
  b.setAttribute("aria-pressed",String(id===method));
  b.querySelector("span").textContent=n+" / "+filtered.length;
  let bar=b.querySelector("meter");bar.max=filtered.length;bar.value=n;
 }
 $("explain").textContent=methods[method][1];$("time").setAttribute("aria-pressed",String(timeline));$("rank").setAttribute("aria-pressed",String(!timeline));
 const docs=DATA.cases[q.profile], packet=q.ranks[method];
 const order=timeline?Object.keys(docs).sort((a,b)=>(docs[a].date||"9999").localeCompare(docs[b].date||"9999")||a.localeCompare(b)):packet;
 const hits=q.need.filter(id=>packet.includes(id)).length, lost=q.need.length-hits;
 $("status").textContent=timeline?order.length+" approved records · "+lost+(lost===1?" required source missed":" required sources missed"):hits+" of "+q.need.length+" required "+(q.need.length===1?"source":"sources")+" found";
 $("jump").hidden=!lost;$("jump").textContent=timeline?"Jump to first miss ↓":"Show missing records ↓";
 $("rows").replaceChildren();
 for(const id of order){
  const rec=docs[id],target=q.need.includes(id),idx=packet.indexOf(id),missing=target&&idx===-1;
  const row=el("article","","row"+(target?missing?" miss":" match":""));
  const h=el("div","","headrow");h.append(el("b",missing?"Missed source":target?"Required source":"Other record"),el("span",idx>=0?"Rank "+(idx+1):"Outside first five"));
  row.append(h,el("p",rec.text),el("div",(rec.date||"Undated")+" · "+rec.concept+" · "+(rec.date?rec.role:"date unknown"),"role"));
  if(missing)row.tabIndex=-1;$("rows").append(row);
 }
}
$("type").onchange=$("which").onchange=$("needed").onchange=filter;
if(location.hash==="#four")$("needed").value="4";
$("prev").onclick=()=>{pos=(pos+filtered.length-1)%filtered.length;draw()};
$("next").onclick=()=>{pos=(pos+1)%filtered.length;draw()};
$("time").onclick=()=>{timeline=true;draw()};$("rank").onclick=()=>{timeline=false;draw()};
$("jump").onclick=()=>{timeline=true;draw();const missed=document.querySelector(".miss");if(missed){missed.focus({preventScroll:true});missed.scrollIntoView({block:"center"})}};
$("top").onclick=()=>{$("type").focus();$("type").scrollIntoView({block:"center"})};
filter();
