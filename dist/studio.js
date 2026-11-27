"use strict";
(() => {
  let recipes=[], board=null, activeTab="wordplay", stage=1, picks=[];
  let epoch=0, pollTimer=0, starting=false, loadingSaved=false, selectionRevision=0, checkToken=0;
  const stageNames=["","Bucket","Shortlist","Finalize name"];
  const pendingChanges=new Set();
  const freshTabs=()=>Object.fromEntries(recipes.map(r=>[r.id,{state:"loading",names:[],usage:null,message:""}]));
  const ready=studioSettings.then(cfg=>{recipes=cfg.recipes||[];});
  ready.catch(()=>{});

  function tabButton(label,selected,id,panel,activate){
    const button=action(label,activate);
    button.id=id;
    button.setAttribute("role","tab");
    button.setAttribute("aria-selected",String(selected));
    button.setAttribute("aria-controls",panel);
    button.tabIndex=selected?0:-1;
    return button;
  }
  for(const id of ["recipeTabs","bucketTabs"]){
    $(id).addEventListener("keydown",event=>{
      const tabs=Array.from($(id).querySelectorAll("button"));
      if(!(document.activeElement instanceof HTMLButtonElement)) return;
      let index=tabs.indexOf(document.activeElement);
      if(index<0 || !["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      event.preventDefault();
      if(event.key==="Home") index=0;
      else if(event.key==="End") index=tabs.length-1;
      else index=(index+(event.key==="ArrowRight"?1:-1)+tabs.length)%tabs.length;
      tabs[index].click();
    });
  }

  function drawBoard(){
    const recipe=recipes.find(r=>r.id===activeTab);
    const tabs=$("recipeTabs"), names=$("batchNames"), refresh=/** @type {HTMLButtonElement} */($("refreshRecipe"));
    const focused=document.activeElement?.id;
    tabs.replaceChildren(...recipes.map(r=>tabButton(r.label,r.id===activeTab,"tab-"+r.id,"recipePanel",()=>{
      activeTab=r.id;drawBoard();$("tab-"+r.id).focus();
    })));
    $("boardBrief").textContent=board?.brief||"Start with a business idea on the Create page.";
    const tab=board?.tabs?.[activeTab];
    $("recipeTitle").textContent=recipe?recipe.label:"";
    $("recipePanel").setAttribute("aria-labelledby","tab-"+activeTab);
    refresh.disabled=!board?.id || !tab || tab.state==="loading";
    $("bucketJump").textContent="Open bucket ("+picks.length+")";
    names.replaceChildren();
    if(!recipe || !tab){
      $("recipeUsage").textContent="";$("boardStatus").textContent="";return;
    }
    const model=engineNames[recipe.model]||recipe.model;
    $("recipeUsage").textContent="Preferred model · "+model+" · Research · "+recipe.research;
    const usage=tab.usage;
    if(usage){
      const sources=[...new Set(usage.research.filter(e=>e.status==="Results returned").map(e=>e.source))];
      const source=usage.model?"Model response from "+modelLabel(usage.model,usage.key_slot):"No API names received";
      $("recipeUsage").textContent=source+(sources.length?" · Research from "+sources.join(" + "):"");
    }
    $("boardStatus").textContent=tab.state==="loading"?(tab.names.length?"Finding ten more names…":"Finding names…"):
      tab.message || tab.names.length+" names";
    const feedback=[...(tab.state==="error"?[]:usage?.failures||[]),...(usage?.key_events||[])];
    if(feedback.length && tab.state!=="loading"){
      const details=make("details");details.append(make("summary","Provider feedback"));
      for(const f of feedback) details.append(make("p",modelLabel(f.provider,f.key_slot)+" · "+f.reason));
      $("boardStatus").append(details);
    }
    const ids=new Set(picks.map(p=>p.id));
    for(const row of tab.names){
      const card=make("article",undefined,"name-card");
      const head=make("div",undefined,"head");
      head.append(make("h3",row.name),make("small",row.score+"/100"));
      card.append(head,make("p",row.meaning),make("small",modelLabel(row.name_source,row.key_slot)+" · "+row.category));
      if(row.technique) card.append(link("GitHub technique",row.technique.url));
      const added=ids.has(row.id);
      const button=action(added?"In bucket":"Add to bucket",()=>changePick(row,1,true));
      button.disabled=added||pendingChanges.has(row.id);
      button.setAttribute("aria-label",(added?"In bucket: ":"Add to bucket: ")+row.name);
      card.append(button);names.append(card);
    }
    if(focused?.startsWith("tab-")) document.getElementById(focused)?.focus();
  }

  async function reloadPicks(){
    const revision=++selectionRevision;
    const found=await api("studio/selections");
    if(revision!==selectionRevision) return;
    picks=found;
    drawBuckets();drawBoard();
  }
  async function changePick(row,next,first=false){
    if(pendingChanges.has(row.id)) return;
    pendingChanges.add(row.id);
    const payload=first?{name:row.name,stage:1,board:board.id}:{name:row.name,stage:next,from:row.stage};
    try {
      await api("studio/selections",payload);
      await reloadPicks();
      tell(next?"Saved to "+stageNames[next]+".":"Removed from bucket.");
    } finally {pendingChanges.delete(row.id);drawBuckets();drawBoard();}
  }
  function drawBuckets(){
    const tabs=$("bucketTabs"),out=$("bucketRows");
    tabs.replaceChildren(...[1,2,3].map(s=>tabButton(stageNames[s]+" ("+picks.filter(p=>p.stage>=s).length+")",
      stage===s,"stage-"+s,"bucketRows",()=>{stage=s;$("bucketChecks").replaceChildren();drawBuckets();$("stage-"+s).focus();})));
    out.setAttribute("aria-labelledby","stage-"+stage);
    out.replaceChildren();
    const rows=picks.filter(p=>p.stage>=stage);
    if(!rows.length){
      out.append(make("p",["","Add names from any search tab to start your bucket.","Select names from your bucket to build a shortlist.","Choose names from your shortlist to finalize them."][stage],"intro"));return;
    }
    for(const row of rows){
      const line=make("div",undefined,"row"),title=make("div",undefined,"grow");
      title.append(make("strong",row.name),make("small",row.meaning));line.append(title);
      if(row.stage===stage){
        if(stage<3) line.append(action(stage===1?"Shortlist":"Finalize",()=>changePick(row,stage+1)));
        line.append(action(["","Remove","Back to bucket","Back to shortlist"][stage],()=>changePick(row,stage-1)));
      }else line.append(make("small","In "+stageNames[row.stage]));
      if(stage===3) line.append(action("Check availability",async()=>{
        // Only the latest click may write to the panel, and a failure must replace "Checking…".
        const out=$("bucketChecks"), token=++checkToken;
        out.textContent="Checking "+row.name+"…";
        try{
          const result=await api("studio/verify",{id:row.id});
          if(token===checkToken && stage===3) out.replaceChildren(make("h2",row.name),evidenceList(result.checks));
        }catch(err){
          if(token===checkToken && stage===3) out.textContent="Could not check "+row.name+". "+err.message;
        }
      }));
      out.append(line);
    }
  }

  function watch(version){
    clearTimeout(pollTimer);
    if(!board?.id || !Object.values(board.tabs).some(tab=>tab.state==="loading")) return;
    pollTimer=window.setTimeout(async()=>{
      try{
        const updated=await api("studio/board?id="+encodeURIComponent(board.id));
        if(version!==epoch) return;
        const changed=JSON.stringify(board.tabs[activeTab])!==JSON.stringify(updated.tabs[activeTab]);
        board=updated;if(changed)drawBoard();watch(version);
      }catch(err){
        if(version!==epoch) return;
        $("boardStatus").textContent=err.message;
        if(err.message.includes("expired")){board=null;save("boardId",null);}
        else pollTimer=window.setTimeout(()=>watch(version),1500);
      }
    },650);
  }
  async function startSearch(){
    if(starting || !form.reportValidity()) return;
    starting=true;
    const version=++epoch, brief=values();
    clearTimeout(pollTimer);tell("");$("formError").textContent="";
    try{
      await ready;
      activeTab=recipes[0]?.id||"wordplay";
      board={id:null,brief:controls.brief.value,tabs:freshTabs()};drawBoard();navigate("board");
      const opened=await api("studio/start",brief);
      if(version!==epoch)return;
      board=opened;save("boardId",board.id);drawBoard();watch(version);
    }catch(err){board=null;save("boardId",null);$("formError").textContent=err.message;navigate("create");}
    finally{starting=false;}
  }
  form.onsubmit=event=>{event.preventDefault();startSearch();};
  $("refreshRecipe").onclick=async()=>{
    const id=board?.id,code=activeTab;
    if(!id||board.tabs[code].state==="loading")return;
    const version=++epoch,previous=board.tabs[code].state;
    clearTimeout(pollTimer);board.tabs[code].state="loading";drawBoard();
    let started=false;
    try{
      await api("studio/refresh",{id,tab:code});
      started=true;
      if(version===epoch){
        const updated=await api("studio/board?id="+encodeURIComponent(id));
        if(version===epoch){board=updated;drawBoard();}
      }
    }catch(err){
      // If the server already started the batch, stay "loading" so polling picks up its names.
      if(version===epoch){if(!started)board.tabs[code].state=previous;tell(err.message);drawBoard();}
    }
    finally{if(version===epoch)watch(version);}
  };
  async function enter(){
    if(location.hash!=="#buckets" && location.hash!=="#board") return;
    try{
      await ready;
      if(!board && !starting && !loadingSaved && read("boardId",null)){
        loadingSaved=true;
        const version=epoch;
        try{const old=await api("studio/board?id="+encodeURIComponent(read("boardId",null)));
          if(version===epoch){board=old;watch(version);}
        }catch(err){if(version===epoch && err.message.includes("expired"))save("boardId",null);}
        finally{loadingSaved=false;}
      }
      drawBoard();await reloadPicks();
    }catch(err){tell(err.message);}
  }
  window.addEventListener("hashchange",enter);enter();
})();
