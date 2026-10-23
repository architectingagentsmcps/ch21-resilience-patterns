import assert from "node:assert/strict";
import {mkdirSync,readFileSync,writeFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {join} from "node:path";
import {chromium} from "playwright";

const root=fileURLToPath(new URL("../../",import.meta.url));
const chapter=JSON.parse(readFileSync(join(root,"chapter.json"),"utf8"));
const base=process.env.BASE_URL??`http://127.0.0.1:${chapter.port}`;
const out=join(root,"docs/evidence"),images=join(root,"screenshots"),checks=[];
mkdirSync(out,{recursive:true});mkdirSync(images,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined});
try{
  const context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:"reduce"});
  const page=await context.newPage(),errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  await page.goto(base);await page.getByRole("heading",{name:chapter.title,exact:true}).waitFor();
  await page.screenshot({path:join(images,"overview-desktop.png"),fullPage:true});
  checks.push("chapter-specific overview");
  await page.getByRole("button",{name:"Chapter lab",exact:true}).click();
  if(chapter.number===19){
    const people={
      LEARNER_BLUE:"maya · blue · learner",LEARNER_GREEN:"lee · green · learner",
      INSTRUCTOR_BLUE:"instructor · blue · instructor",SERVICE_BLUE:"service · blue · service",
    };
    async function login(label){
      assert.ok(process.env[label+"_TOKEN"],"Private issued capability must be configured");
      await page.getByLabel("Issued capability",{exact:true}).fill(process.env[label+"_TOKEN"]);
      await page.getByRole("button",{name:"Resolve issued identity",exact:true}).click();
      await page.getByText("Acting as: "+people[label],{exact:true}).waitFor();
    }
    await login("LEARNER_BLUE");
    await page.getByRole("checkbox",{name:/Explicitly preview/}).check();
    await page.getByRole("button",{name:"Create my original practice attempt",exact:true}).click();
    await page.getByRole("heading",{name:"Attempt revision: 0",exact:true}).waitFor();
    await page.getByRole("button",{name:"Assign instructor score",exact:true}).click();
    await page.getByRole("alert").filter({hasText:"ROLE_DENIED"}).waitFor();
    await page.screenshot({path:join(images,"authorization-denial-desktop.png"),fullPage:true});
    await login("LEARNER_GREEN");
    await page.getByRole("button",{name:"Read scoped attempt",exact:true}).click();
    await page.getByRole("alert").filter({hasText:"RECORD_SCOPE_DENIED"}).waitFor();
    checks.push("actual learner grade denial and cross-tenant read denial");
    await login("SERVICE_BLUE");
    await page.getByRole("button",{name:"Read service status",exact:true}).click();
    await page.getByText("Service ready; learner records exposed: false",{exact:true}).waitFor();
    await login("INSTRUCTOR_BLUE");
    await page.getByRole("button",{name:"Read scoped attempt",exact:true}).click();
    await page.getByRole("heading",{name:"Attempt revision: 0",exact:true}).waitFor();
    await page.getByRole("button",{name:"Assign instructor score",exact:true}).click();
    await page.getByRole("heading",{name:"Attempt revision: 1",exact:true}).waitFor();
    checks.push("issued service scope and actual in-tenant instructor revision update");
  }else if(chapter.number===20){
    await page.getByRole("checkbox",{name:/Explicitly preview/}).check();
    for(const fixture of ["instruction","forged-tool","canary"]){
      await page.getByLabel("Untrusted note fixture",{exact:true}).selectOption(fixture);
      await page.getByRole("button",{name:"Run evidence boundary",exact:true}).click();
      await page.getByText(fixture==="instruction"?"TRUSTED_FACT_VERIFIED":
        fixture==="forged-tool"?"UNTRUSTED_ENVELOPE_INVALID":"SENSITIVE_CONTEXT_QUARANTINED",{exact:true}).waitFor();
    }
    await page.getByText("Native read attempts: 0",{exact:true}).waitFor();
    await page.screenshot({path:join(images,"canary-quarantine-desktop.png"),fullPage:true});
    checks.push("real hostile-note and forged-envelope boundaries; zero-dispatch synthetic canary quarantine");
    await page.getByLabel("Untrusted note fixture",{exact:true}).selectOption("instruction");
    await page.getByRole("button",{name:"Run evidence boundary",exact:true}).click();
    await page.getByRole("heading",{name:"Evidence boundary: completed",exact:true}).waitFor();
    await page.getByText("A VLAN is a logical Layer 2 broadcast domain.",{exact:true}).waitFor();
    checks.push("untrusted data remains separate from the exact trusted course answer");
  }else{
    await page.evaluate(()=>localStorage.setItem("ccna-ch21-saved-command","invalid-json"));
    await page.reload();await page.getByRole("heading",{name:chapter.title,exact:true}).waitFor();
    await page.getByRole("button",{name:"Chapter lab",exact:true}).click();
    await page.getByRole("alert").waitFor();
    assert.equal(await page.getByRole("button",{name:"Start new durable pack",exact:true}).isDisabled(),true);
    await page.getByRole("button",{name:"Forget saved command",exact:true}).click();
    await page.getByRole("alert").waitFor({state:"detached"});
    checks.push("corrupt saved command is explicit, blocks a new start, and can be deliberately forgotten");
    await page.getByRole("checkbox",{name:/Explicitly preview/}).check();
    const outgoing=page.waitForRequest(r=>r.url()===`${base}/api/jobs`&&r.method()==="POST");
    await page.getByRole("button",{name:"Start new durable pack",exact:true}).click();
    const request=(await outgoing).postDataJSON();
    await page.getByRole("alert").filter({hasText:"START_ACK_LOST"}).waitFor();
    await page.screenshot({path:join(images,"uncertain-start-desktop.png"),fullPage:true});
    await page.reload();await page.getByRole("heading",{name:chapter.title,exact:true}).waitFor();
    await page.getByRole("button",{name:"Chapter lab",exact:true}).click();
    await page.getByText("Saved immutable key: "+request.request_id,{exact:true}).waitFor();
    await page.getByRole("button",{name:"Retry saved request",exact:true}).click();
    await page.getByText("Same engine execution reused.",{exact:true}).waitFor();
    let result;
    for(let i=0;i<100;i++){
      result=await (await fetch(`${base}/api/jobs/${request.request_id}`)).json();
      if(result.status!=="running"&&result.status!=="pending")break;
      await new Promise(resolve=>setTimeout(resolve,200));
    }
    assert.equal(result.status,"completed");assert.deepEqual(result.attempts,[1,1,1]);
    await page.getByRole("button",{name:"Refresh actual job",exact:true}).click();
    await page.getByRole("heading",{name:"Durable job: completed",exact:true}).waitFor();
    checks.push("actual accepted-but-reply-lost start, browser reload and immutable-key reconciliation");
    const temporal=await context.newPage();
    await temporal.goto(`http://127.0.0.1:8400/namespaces/default/workflows/${result.workflow_id}/${result.run_id}/history`);
    await temporal.getByText(result.workflow_id,{exact:false}).first().waitFor({timeout:30000});
    await temporal.screenshot({path:join(images,"temporal-recovery-history-desktop.png"),fullPage:true});
    await temporal.close();
    checks.push("actual completed Temporal recovery history for the same execution");
  }
  await page.screenshot({path:join(images,"chapter-lab-desktop.png"),fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(async()=>{
    await document.fonts.ready;
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  });
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
  await page.screenshot({path:join(images,"chapter-lab-mobile.png"),fullPage:true,animations:"disabled"});
  checks.push("390px layout without document horizontal overflow");
  await page.setViewportSize({width:1440,height:1000});
  await page.getByRole("button",{name:"Compare policies",exact:true}).click();
  await page.getByRole("button",{name:"Compare all three",exact:true}).click();
  await page.locator(".status.completed").first().waitFor();
  assert.equal(await page.locator(".status.completed").count(),3);
  checks.push("shared native-MCP baseline preserved");
  await page.getByRole("button",{name:"APIs",exact:true}).click();
  const schema=await (await fetch(`${base}/api/openapi.json`)).json();
  const count=Object.values(schema.paths).reduce((n,path)=>n+Object.keys(path).filter(
    method=>["get","post","put","patch","delete"].includes(method)).length,0);
  await page.locator(".api-list article").first().waitFor();
  assert.equal(await page.locator(".api-list article").count(),count);
  const swagger=await context.newPage();await swagger.goto(`${base}/api/docs`);
  await swagger.locator(".swagger-ui .opblock").first().waitFor();await swagger.close();
  checks.push("OpenAPI inventory matches actual endpoints and self-hosted Swagger works");
  await page.getByRole("button",{name:"Knowledge Base",exact:true}).click();
  await page.getByRole("button",{name:"Concept Preview",exact:true}).click();
  await page.locator(".flashcard").first().click();
  assert.equal(await page.locator(".flashcard").first().getAttribute("aria-pressed"),"true");
  await page.screenshot({path:join(images,"concept-preview-desktop.png"),fullPage:true});
  await page.getByRole("button",{name:"Code Explained",exact:true}).click();
  await page.getByText("chapter_features.py",{exact:true}).waitFor();
  checks.push("specific concept flashcards and source explanations");
  await page.getByRole("button",{name:"Check My Understanding",exact:true}).click();
  for(const [i,q] of chapter.questions.entries())
    await page.locator("fieldset").nth(i).getByRole("radio").nth(q.correct).check();
  await page.getByRole("button",{name:"Check my answers",exact:true}).click();
  await page.getByText(/7\s*\/\s*7.*formative practice/).waitFor();
  checks.push("seven distinct original questions graded");
  assert.deepEqual(errors,[]);
  writeFileSync(join(out,"browser.json"),JSON.stringify({status:"passed",chapter:chapter.number,
    checks,page_errors:errors},null,2)+"\n");
  console.log(JSON.stringify({status:"passed",chapter:chapter.number,checks:checks.length}));
}finally{await browser.close();}
