const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");
const fixture = process.env.STANEAI_E2E_FIXTURE === "1";
const privateTest = fixture && process.env.STANEAI_E2E_PRIVATE === "1";
const appUrl = process.env.APP_URL || "http://127.0.0.1:8765";

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH || undefined, headless: true });
  try {
    if(privateTest){
      const anonymous=await browser.newContext({ignoreHTTPSErrors:true});
      for(const path of ["/","/app.js","/api/settings","/api/studio/selections"]){
        assert.equal((await anonymous.request.get(new URL(path,appUrl).href)).status(),401);
      }
      await anonymous.close();
    }
    for (const width of [1280,390]) {
      const user=width===1280?"founder":"cofounder";
      const credentials=privateTest?{username:user,password:process.env["STANEAI_"+user.toUpperCase()+"_PASSWORD"],origin:appUrl}:undefined;
      const context = await browser.newContext({viewport:{width,height:850},httpCredentials:credentials,ignoreHTTPSErrors:privateTest});
      const page = await context.newPage();
      const errors=[];
      page.on("pageerror",e=>errors.push(e.message));
      await page.goto(appUrl);
      const available=await (await page.request.get(new URL("/api/settings",page.url()).href)).json();
      assert.equal(available.free_only,true);
      assert.equal(await page.locator("#engine, #search_provider, [name=mode]").count(),0);
      await page.getByRole("button",{name:"Skincare"}).click();
      assert.equal(await page.locator("#sampleCategory").textContent(),"Beauty & care");
      await page.getByRole("button",{name:"Tiffin service"}).click();
      await page.getByRole("button",{name:"Name Search",exact:true}).click();
      await page.locator("#recipeTabs button").nth(4).waitFor();
      const sets=[];
      for (const tab of ["Wordplay","Market","Discovery","Minimal","Story"]){
        await page.getByRole("tab",{name:tab,exact:true}).click();
        await page.locator("#batchNames article").first().waitFor({timeout:120000});
        const names=await page.locator("#batchNames h3").allTextContents();
        assert.ok(names.length>=1 && names.length<=10);
        const sources=await page.locator("#batchNames article > small").allTextContents();
        assert.equal(sources.length,names.length);
        assert.ok(sources.every(source=>/^(OpenRouter|Gemini|Groq|Cerebras) · key [1-4] · /.test(source)));
        if (fixture) {
          const model={Wordplay:"Gemini",Market:"Groq",Discovery:"OpenRouter",Minimal:"Gemini",Story:"Groq"}[tab];
          assert.ok(sources.every(source=>source.startsWith(model+" · key 2 · ")));
        }
        sets.push(names);
      }
      assert.equal(new Set(sets.flat()).size,sets.flat().length);
      const chosen=sets[4][0];
      await page.getByRole("button",{name:"Add to bucket: "+chosen,exact:true}).click();
      await page.getByRole("button",{name:"In bucket: "+chosen,exact:true}).waitFor();
      await page.getByRole("button",{name:"Refresh tab"}).click();
      await page.waitForFunction(old=>document.querySelectorAll("#batchNames h3").length>0 &&
        !Array.from(document.querySelectorAll("#batchNames h3")).some(e=>old.includes(e.textContent)),sets[4],{timeout:120000});
      await page.getByRole("tab",{name:"Market",exact:true}).click();
      assert.deepEqual(await page.locator("#batchNames h3").allTextContents(),sets[1]);
      await page.getByRole("link",{name:"Buckets",exact:true}).click();
      const pick=page.locator("#bucketRows .row").filter({has:page.getByText(chosen,{exact:true})});
      await pick.getByRole("button",{name:"Shortlist",exact:true}).click();
      await page.getByRole("tab",{name:/^Shortlist/}).click();
      await pick.getByRole("button",{name:"Finalize",exact:true}).click();
      await page.getByRole("tab",{name:/^Finalize name/}).click();
      await pick.getByRole("button",{name:"Check availability"}).click();
      await page.locator("#bucketChecks").getByRole("heading",{name:chosen,exact:true}).waitFor();
      assert.match(await page.locator("#bucketChecks").innerText(),/Google Play/);
      await page.reload();
      await page.getByRole("tab",{name:/^Finalize name/}).click();
      await pick.getByRole("button",{name:"Back to shortlist"}).click();
      await page.getByRole("tab",{name:/^Shortlist/}).click();
      await pick.getByRole("button",{name:"Back to bucket"}).click();
      await page.getByRole("tab",{name:/^Bucket/}).click();
      await pick.getByRole("button",{name:"Remove"}).click();
      await page.getByRole("link",{name:"Create",exact:true}).click();
      await page.getByRole("button",{name:"Tiffin service"}).click();
      await page.getByRole("button",{name:"Generate research report",exact:true}).click();
      await page.getByRole("heading",{name:"Your shortlist"}).waitFor();
      const finalists=await page.locator("#ranked .row").count();
      assert.ok(finalists>=2 && finalists<=10);
      assert.match(await page.locator("#summary").innerText(),/\d+ from (OpenRouter|Gemini|Groq|Cerebras)/);
      assert.match(await page.locator("#ranked .row").first().innerText(),/key [1-4]/);
      assert.equal(await page.locator("#ranked a[href*='play.google.com/store/search']").count(),finalists);
      assert.match(await page.locator("#resultLead").innerText(),/verification pending|Provisional pick/i);
      await page.locator("#ranked input").nth(0).check();
      await page.locator("#ranked input").nth(1).check();
      await page.getByRole("button",{name:"Compare selected"}).click();
      assert.equal(await page.locator("#compareBody tr").count(),3);
      await page.getByRole("link",{name:"Back to shortlist"}).last().click();
      await page.getByRole("button",{name:"Save",exact:true}).first().click();
      await page.getByRole("link",{name:"Favorites",exact:true}).click();
      assert.equal(await page.locator("#savedBody .row").count(),1);
      await page.getByRole("button",{name:"Analysis",exact:true}).last().click();
      await page.getByRole("heading",{name:"Verification",exact:true}).waitFor();
      const repoSearch=new URL(await page.getByRole("link",{name:"Search GitHub for this name"}).getAttribute("href"));
      assert.equal(repoSearch.hostname,"github.com");
      assert.equal(repoSearch.searchParams.get("type"),"repositories");
      await page.getByRole("button",{name:"More minimalist"}).click();
      await page.getByRole("heading",{name:"Your shortlist"}).waitFor();
      const dl=page.waitForEvent("download");
      await page.getByRole("button",{name:"Export report"}).click();
      const download=await dl;
      assert.equal(download.suggestedFilename(),"staneai-naming-report.json");
      const exported=JSON.parse(await fs.readFile(await download.path(),"utf8"));
      assert.ok(exported.names.length>0);
      assert.ok(exported.names.every(row=>row.name_source===exported.engine && row.key_slot>=1 && row.key_slot<=4));
      assert.equal(exported.names[0].name,await page.locator("#ranked .row strong").first().textContent());
      await page.getByRole("link",{name:"Settings",exact:true}).click();
      await page.locator("#connections .row").first().waitFor();
      assert.match(await page.locator("#connections").innerText(),/OpenRouter/);
      await page.locator("#theme").selectOption("dark");
      assert.equal(await page.locator("html").getAttribute("data-theme"),"dark");
      await page.locator("#theme").selectOption("light");
      await page.getByRole("link",{name:"Create",exact:true}).click();
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      if(fixture){
        await page.locator("#brief").fill("E2E provider outage for a coffee shop");
        await page.getByRole("button",{name:"Name Search",exact:true}).click();
        for(const tab of ["Wordplay","Market","Discovery","Minimal","Story"]){
          await page.getByRole("tab",{name:tab,exact:true}).click();
          await page.waitForFunction(()=>document.querySelector("#boardStatus")?.textContent.includes("HTTP 503"));
          assert.equal(await page.locator("#batchNames article").count(),0);
        }
        await page.getByRole("link",{name:"Create",exact:true}).click();
        await page.getByRole("button",{name:"Generate research report",exact:true}).click();
        await page.waitForFunction(()=>document.querySelector("#formError")?.textContent.includes("HTTP 503"));
        await page.getByRole("button",{name:"Handloom",exact:true}).click();
        await page.getByRole("button",{name:"Name Search",exact:true}).click();
        await page.locator("#batchNames article").first().waitFor();
        assert.match(await page.locator("#batchNames article > small").first().textContent(),/Gemini · key 2/);
      }
      assert.deepEqual(errors,[]);
      console.log("Passed browser workflow at "+width+"px");
      await context.close();
    }
  } finally { await browser.close(); }
})().catch(e=>{console.error(e.message);process.exitCode=1;});
