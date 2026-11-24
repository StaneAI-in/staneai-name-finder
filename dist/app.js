"use strict";
const $ = id => document.getElementById(id);
const make = (tag, text, css) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (css) e.className = css;
  return e;
};
function action(label, fn) {
  const b = make("button", label);
  b.type = "button";
  b.addEventListener("click", () => Promise.resolve().then(fn).catch(err => tell(err.message)));
  return b;
}
function link(label, url) {
  const a = make("a",label);
  try {
    if (["https:","http:"].includes(new URL(url).protocol)) {
      a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    }
  } catch {}
  return a;
}
function read(key, fallback) {
  try { return JSON.parse(localStorage.getItem("stane."+key)) ?? fallback; }
  catch { return fallback; }
}
function save(key, value) {
  try { localStorage.setItem("stane."+key,JSON.stringify(value)); }
  catch { tell("Browser storage is full. This session still works."); }
}
function tell(text) { $("message").textContent=text; }
async function api(path, body) {
  const options = body===undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
  const r = await fetch("/api/"+path,options);
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || "Request failed.");
  return data;
}
const form=/** @type {HTMLFormElement} */ ($("briefForm"));
const controls = {
  theme: /** @type {HTMLSelectElement} */ ($("theme")),
  style: /** @type {HTMLSelectElement} */ ($("style")),
  brief: /** @type {HTMLTextAreaElement} */ ($("brief")),
  submit: /** @type {HTMLButtonElement} */ ($("submit")),
  cancel: /** @type {HTMLButtonElement} */ ($("cancel"))
};
const engineNames={local:"Local brainstorm",ai:"OpenAI",cerebras:"Cerebras",gemini:"Gemini",groq:"Groq",openrouter:"OpenRouter"};
const providerNames={...engineNames,serper:"Serper",serpapi:"SerpApi (web and Google Play)",tavily:"Tavily",searchapi:"SearchApi",reader:"Jina Reader"};
function modelLabel(provider, slot) {
  return (engineNames[provider] || provider || "") + (slot ? " · key "+slot : "");
}

const fields={industry:"Industry",services:"Products and services",vision:"Mission and vision",audience:"Target audience",competitors:"Competitors, comma-separated",personality:"Brand personality",positioning:"Positioning",language:"Preferred language",length:"Maximum name length",words:"Maximum words",required:"Required words, comma-separated",forbidden:"Excluded words, comma-separated",play_country:"Play Store country code",extensions:"Domain extensions",likes:"Names you like",dislikes:"Names to avoid"};
for (const [key,label] of Object.entries(fields)) {
  const el=make("label",label), input=make("input");
  input.name=key; input.maxLength=300;
  if (key==="extensions") input.placeholder=".com, .in";
  if (key==="play_country") { input.placeholder="IN by default"; input.maxLength=2; input.pattern="[a-zA-Z]{2}"; }
  if (key==="market") input.placeholder="India by default";
  if (["length","words"].includes(key)) {input.type="number"; input.min=1; input.max=key==="length"?80:6;}
  el.append(input); $("fields").append(el);
}
let report=null, lastBrief=null, active=null, currentName=null, sequence=0, pending=false;
let favorites=read("favorites",[]), historyItems=read("history",[]), rejected=read("rejected",[]);
const selections=new Set();
const theme=read("theme","light");
document.documentElement.dataset.theme=theme; controls.theme.value=theme;
controls.theme.onchange=()=>{document.documentElement.dataset.theme=controls.theme.value;save("theme",controls.theme.value);};
function navigate(id) {
  if (location.hash==="#"+id) show(); else location.hash=id;
}
function show() {
  let key=location.hash.slice(1)||"create";
  if (!document.querySelectorAll(".view").length) return;
  if (!$(key)?.classList.contains("view")) key="create";
  if (["results","comparison"].includes(key) && !report || key==="analysis" && !currentName || key==="progress" && !active) key="create";
  for(const e of document.querySelectorAll(".view")) if(e instanceof HTMLElement)e.hidden=e.id!==key;
  for(const a of document.querySelectorAll("nav a")) if(a instanceof HTMLAnchorElement)a.classList.toggle("active",a.hash==="#"+key);
  if(key==="settings") loadSettings();
  if(key==="saved") listSaved();
  if(key==="history") listHistory();
  if(key==="results") renderResults();
  window.scrollTo(0,0);
}
window.addEventListener("hashchange",show);
function values(){
  const b={...Object.fromEntries(new FormData(form)),likes:String(new FormData(form).get("likes")||""),rejected:rejected.slice(-200)};
  if (favorites.length && !b.likes) b.likes=favorites.slice(-3).map(i=>i.name).join(", ").slice(0,300);
  return b;
}
function restore(b){
  const country=form.elements.namedItem("play_country");
  if(country instanceof HTMLInputElement) country.value=b.play_country||"";
  for(const [k,v] of Object.entries(b)) {
    const field=form.elements.namedItem(k);
    if ((field instanceof HTMLInputElement || field instanceof HTMLSelectElement || field instanceof HTMLTextAreaElement) && k!=="online" && typeof v==="string") field.value=v;
  }

}
async function generate(extra={}) {
  if(pending) {tell("A run is already in progress.");return;}
  if(!form.reportValidity()) {navigate("create");return;}
  const b={...values(),...extra};
  pending=true; controls.submit.disabled=true; $("formError").textContent=""; tell("");
  const epoch=++sequence;
  try {
    const run=await api(extra.similar?"names/refine":"research/start",b);
    active=run.id; $("stages").replaceChildren(); $("runStatus").textContent="Run started."; controls.cancel.disabled=false;
    navigate("progress");
    while(epoch===sequence) {
      const job=await api("research/status?id="+encodeURIComponent(run.id));
      if(epoch!==sequence) break;
      $("stages").replaceChildren(...job.stages.map(s=>make("li",s)));
      if(job.state==="complete") {
        report=job.report; lastBrief=b; selections.clear();
        historyItems=[{brief:b,report},...historyItems].slice(0,8);
        save("history",historyItems); active=null; navigate("results"); break;
      }
      if(job.state==="failed" || job.state==="cancelled") throw new Error(job.error || "Research cancelled.");
      $("runStatus").textContent=job.stages.at(-1)||"Analyzing your brief…";
      await new Promise(resolve=>setTimeout(resolve,400));
    }
  } catch(e) {active=null; $("formError").textContent=e.message; navigate("create");}
  finally {pending=false;controls.submit.disabled=false;}
}
controls.cancel.onclick=async()=>{if(active){try{await api("research/cancel",{id:active});controls.cancel.disabled=true;$("runStatus").textContent="Cancelling after the current provider request…";}catch(e){tell(e.message);}}};
controls.submit.onclick=()=>generate();
const samples={
  tiffin:["Rasoi","Relay","Tiffin kitchen","Ghar ka khana, on time.","Food & delivery","“Rasoi” evokes home cooking. “Relay” suggests a meal delivered on time."],
  skin:["Dew","Fold","Refillable skincare","A little gentler, every day.","Beauty & care","“Dew” suggests light hydration. “Fold” gives the name a soft, tactile finish."],
  loom:["Taana","Field","Woven clothing","Every thread, a story.","Textiles & craft","“Taana” refers to the warp in weaving. “Field” leaves space for a broader clothing collection."]
};
document.querySelectorAll("[data-example]").forEach(button=>{
  if(!(button instanceof HTMLButtonElement))return;
  button.onclick=()=>{
    const key=button.dataset.sample, sample=samples[key];
    controls.brief.value=button.dataset.example;
    $("printBoard").dataset.identity=key;
    $("sampleName").replaceChildren(document.createTextNode(sample[0]),make("br"),make("em",sample[1]));
    $("posterDescriptor").textContent=sample[2]; $("sampleLine").textContent=sample[3];
    $("sampleCategory").textContent=sample[4]; $("sampleReason").textContent=sample[5]; controls.brief.focus();
  };
});
function evidenceList(rows) {
  const ul=make("ul",undefined,"plain");
  for(const e of rows) {
    const li=make("li"); li.append(make("strong",e.status+" · "),link(e.source,e.url),make("div",e.summary),
      make("small",e.timestamp+" · "+e.limitation));
    for(const src of (e.links||[]).slice(0,5)){const line=make("div");line.append(link(src.title,src.url));li.append(line);}
    ul.append(li);
  }
  return ul;
}
function renderResults() {
  if(!report) return;
  const rows=report.names;
  const info=$("generationInfo");
  info.replaceChildren();
  if(report.generation){
    const counts=new Map();
    for(const row of rows) counts.set(row.name_source,(counts.get(row.name_source)||0)+1);
    $("summary").textContent=Array.from(counts,([source,count])=>count+" from "+(engineNames[source]||source)).join(" · ")+" · "+report.analysis.market;
    if(!report.generation.eligible_models.length)
      info.append(make("p","No naming API is eligible for this run. Check key and free-tier settings."));
    for(const failure of report.generation.failures){
      const step=failure.stage==="profile"?"brief analysis":"name generation";
      info.append(make("p",(engineNames[failure.provider]||failure.provider)+" · "+step+" · "+failure.reason));
    }
    for(const event of report.generation.key_events||[]){
      info.append(make("p",modelLabel(event.provider,event.key_slot)+" · "+event.reason));
    }
    if(report.generation.cloud_candidates && !counts.has(report.engine))
      info.append(make("p","The API returned ideas, but none passed the shortlist filters."));
    if(!report.generation.eligible_models.length || report.generation.failures.length){
      const settings=make("a","View API connections");settings.href="#settings";info.append(settings);
    }
    const method=report.generation.pattern_method;
    if(method && report.generation.pattern_candidates){
      const count=rows.filter(row=>row.technique?.url===method.url).length;
      const description=make("p",report.generation.pattern_candidates+" candidates used a sound pattern adapted from ");
      description.append(link(method.project,method.url),". "+count+" reached this shortlist.");
      info.append(make("h2","GitHub-inspired names"),description);
    }
  } else {
    $("summary").textContent=report.generated+" candidates generated · "+(engineNames[report.engine]||report.engine)+" · "+report.analysis.market;
  }
  const lead=report.winner?rows.find(r=>r.name===report.winner):rows[0];
  $("resultLead").replaceChildren(make("span",report.winner?"Provisional pick":"Top branding score · verification pending","lead-label"),
    make("h2",lead.name),make("p",lead.meaning),make("p",lead.score+"/100 branding · "+lead.coverage+"% verification coverage"));
  const wrap=$("ranked");wrap.replaceChildren();
  for(const row of rows){
    const line=make("div",undefined,"row"), checkbox=make("input"), title=make("div",undefined,"grow");
    checkbox.type="checkbox";checkbox.setAttribute("aria-label","Compare "+row.name);checkbox.checked=selections.has(row.name);
    checkbox.onchange=()=>{if(checkbox.checked && selections.size>=5){checkbox.checked=false;tell("Choose up to five names.");}
      else if(checkbox.checked)selections.add(row.name);else selections.delete(row.name);};
    title.append(make("strong",row.name),make("small",[row.category,modelLabel(row.name_source,row.key_slot),row.score+"/100",row.risk].filter(Boolean).join(" · ")));
    if(row.technique){
      const method=make("small",row.meaning+" ");
      method.append(link("GitHub technique",row.technique.url));
      title.append(method);
    }
    const play=row.checks?.find(check=>check.source==="Google Play");
    if(play){
      const status=make("small","Google Play ("+play.country+") \u00b7 "+play.label+" \u00b7 ");
      const hit=play.links?.[0];
      status.append(link(hit ? hit.title : "Search store",hit ? hit.url : play.url));
      title.append(status);
    }
    line.append(checkbox,title,action("Analysis",()=>detail(row)),action(favorites.some(f=>f.name===row.name)?"Unsave":"Save",()=>toggleSave(row)));
    wrap.append(line);
  }
  const a=report.analysis;
  $("marketEvidence").replaceChildren(make("p",a.industry+" · "+a.market+" · "+a.audience+" · "+a.style),
    make("p","Assumed fields: "+(a.assumptions.join(", ")||"none")+". Correct them under Advanced preferences."),
    make("p","Profile source · "+(a.profile_source||"Local analysis")),make("p","Semantic cues · "+a.keywords.join(", ")),evidenceList(report.market),evidenceList(a.vocabulary_evidence||[]),evidenceList(a.reader_evidence||[]));
  $("marketEvidence").append(make("p","Possible trademark classes for manual review: "+a.trademark_class_leads));
  if(report.provider_notes?.length) $("marketEvidence").append(make("p","Provider status · "+report.provider_notes.join(", ")));
  for(const p of a.observed_naming_patterns||[]){
    const line=make("p","Repeated wording in market results: "+p.word+" ");
    p.sources.forEach((url,i)=>line.append(link("Source "+(i+1)+" ",url)));
    $("marketEvidence").append(line);
  }
  if(!report.market.length) $("marketEvidence").append(make("p","Live market research was not requested or the query budget was zero."));
}
function toggleSave(row) {
  const exists=favorites.some(f=>f.name===row.name);
  favorites=exists?favorites.filter(f=>f.name!==row.name):[...favorites,{...row,savedBrief:lastBrief}];
  save("favorites",favorites);
  renderResults();listSaved();tell(exists?"Favorite removed.":"Favorite saved.");
}
function detail(row,brief=lastBrief) {
  currentName=row;
  const out=$("analysisBody");
  out.replaceChildren(make("h1",row.name),make("p",row.meaning),make("p",row.score+"/100 branding · "+row.coverage+"% verification coverage · "+row.risk),make("small",row.risk_score==null?"Conflict score pending verification.":"Observed conflict score: "+row.risk_score+"/100, based on checked sources."));
  if(row.name_source) out.append(make("p","Generated by "+modelLabel(row.name_source,row.key_slot)));
  if(row.technique){
    const method=make("p",row.technique.method+" · ");
    method.append(link(row.technique.project+" on GitHub",row.technique.url));
    out.append(method);
  }
  for (const [label,value] of Object.entries({Category:row.category,Pronunciation:row.pronunciation,Association:row.origin,
    Positioning:row.positioning,"Cultural review":row.cultural,Expansion:row.expansion,"Design direction":row.colors.join(" / ")+" · "+row.typography}))
    out.append(make("p",label+" · "+value));
  out.append(make("h2","Matching taglines"),...row.taglines.map(t=>make("p",t)),make("h2","Score breakdown"),
    make("p",Object.entries(row.breakdown).map(([key,value])=>key+" "+value).join(" · ")),make("h2","Verification"),evidenceList(row.checks),
    evidenceList(row.searches||[]));
  const actions=make("div",undefined,"actions");
  const repoName=row.name.replace(/[^\p{L}\p{M}\p{N}]+/gu," ").trim();
  if(repoName) actions.append(link("Search GitHub for this name","https://github.com/search?"+new URLSearchParams({type:"repositories",q:repoName+" in:name"})));
  if(brief){
    actions.append(action("Find similar names",()=>{restore(brief);return generate({similar:row.name});}),
      action("Shorter names",()=>{restore(brief);const lengthField=form.elements.namedItem("length");if(lengthField instanceof HTMLInputElement)lengthField.value=String(Math.max(4,Math.min(row.name.length-1,10)));return generate();}),
      action("More luxurious",()=>{restore(brief);controls.style.value="Luxury";return generate();}),
      action("More minimalist",()=>{restore(brief);controls.style.value="Minimalist";return generate();}),
      action("More meaningful",()=>{restore(brief);controls.style.value="Metaphorical";return generate({similar:row.name});}),
      action("Recheck online",async()=>{tell("Checking web, domain and Google Play sources…");
        const result=await api("names/verify",{...brief,name:row.name,online:true});Object.assign(row,result);
        if(report?.names.includes(row)){report.names.sort((a,b)=>Number(a.risk==="Review")-Number(b.risk==="Review")||b.score-a.score);report.winner=report.names.find(r=>r.web_supported&&r.risk!=="Review")?.name||null;}
        save("favorites",favorites);save("history",historyItems);detail(row,brief);tell("Recheck completed.");}));
  }
  actions.append(action("Reject for future runs",()=>{rejected=[...new Set([...rejected,row.name])].slice(-200);save("rejected",rejected);tell("Excluded from future generations.");}));
  out.append(actions);navigate("analysis");
}
function listSaved(){
  const out=$("savedBody");out.replaceChildren();
  if(!favorites.length)out.append(make("p","Save a name from a shortlist to see it here."));
  for(const row of favorites){const line=make("div",undefined,"row");line.append(make("strong",row.name,"grow"),action("Analysis",()=>detail(row,row.savedBrief)),action("Remove",()=>toggleSave(row)));out.append(line);}
}
function listHistory(){
  const out=$("historyBody");out.replaceChildren();
  if(!historyItems.length)out.append(make("p","Your completed runs will appear here."));
  historyItems.forEach((entry,i)=>{const line=make("div",undefined,"row");line.append(make("span",entry.brief.brief,"grow"),make("small",entry.report.created),
    action("Open",()=>{report=entry.report;lastBrief=entry.brief;restore(lastBrief);selections.clear();navigate("results");}),
    action("Delete",()=>{historyItems.splice(i,1);save("history",historyItems);listHistory();}));out.append(line);});
}
$("clear").onclick=async()=>{if(!window.confirm("Delete this browser’s history and the local research cache?"))return;
  try{await api("history/clear",{});historyItems=[];save("history",[]);lastBrief=null;report=null;currentName=null;listHistory();tell("Research history cleared.");}catch(e){tell(e.message);}};
$("more").onclick=()=>{restore(lastBrief);generate({rejected:[...new Set([...rejected,...report.names.map(r=>r.name)])].slice(-200)});};
$("compare").onclick=()=>{
  const rows=report.names.filter(r=>selections.has(r.name));
  if(!rows.length){tell("Select up to five names using the checkboxes.");return;}
  const table=make("table"),head=make("tr");
  ["Name","Brand score","Evidence coverage","Risk","Intended association"].forEach(k=>head.append(make("th",k)));table.append(head);
  rows.forEach(r=>{const tr=make("tr");[r.name,r.score+"/100",r.coverage+"%",r.risk,r.meaning].forEach(v=>tr.append(make("td",v)));table.append(tr);});
  const wrap=make("div",undefined,"tablewrap");wrap.append(table);$("compareBody").replaceChildren(wrap);navigate("comparison");
};
$("export").onclick=()=>{
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}));
  const a=make("a");a.href=url;a.download="staneai-naming-report.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
};
async function loadSettings(){
  const connections=$("connections");
  connections.replaceChildren();
  try{
    const cfg=await api("settings");
    const eligible=new Set([...cfg.eligible_models,...cfg.search_order]);
    if(cfg.reader_eligible) eligible.add("reader");
    $("config").textContent=cfg.free_only?"Free-only mode. When a model key reaches its quota, the server tries the next eligible key.":"Metered APIs are enabled on this server.";
    for(const [code,loaded] of Object.entries(cfg.integrations)){
      const state=eligible.has(code)?"Eligible for requests":cfg.free_only?"Held by free-tier policy":"Check model or account settings";
      const connection=cfg.provider_health?.[code==="reader"?"jina":code];
      const row=make("div",undefined,"row");
      const keys=cfg.key_counts?.[code];
      row.append(make("strong",providerNames[code]||code,"grow"),make("small",loaded?[keys>1?keys+" keys loaded":"Key loaded",state,connection].filter(Boolean).join(" · "):"Key missing"));
      const service=code==="reader"?"jina":code;
      const confirmed=cfg.confirmed_accounts?.includes(service);
      if(loaded && cfg.free_only && ["gemini","groq","serper","tavily","searchapi","jina"].includes(service) && (!eligible.has(code)||confirmed)){
        const label=make("label",undefined,"account-choice"),box=make("input");
        box.type="checkbox";box.checked=!!confirmed;
        box.onchange=async()=>{
          const selected=box.checked;box.disabled=true;
          try{await api("studio/account",{provider:service,confirmed:selected});await loadSettings();}
          catch(err){box.checked=!selected;box.disabled=false;tell(err.message);}
        };
        label.append(box,document.createTextNode("I confirmed paid overages are blocked for every "+(providerNames[code]||code)+" key."));
        row.append(label);
      }
      connections.append(row);
    }
  }catch{ $("config").textContent="Local server unavailable."; }
}
const studioSettings=api("settings");
async function init(){
  try {const cfg=await studioSettings;
    for (const s of cfg.styles)controls.style.append(new Option(s,s));
  }catch(e){$("formError").textContent="Start the local server using Start Name Finder.cmd.";}
  show();
}
init();
