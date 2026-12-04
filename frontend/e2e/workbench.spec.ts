import {competition} from "../src/features/pipeline/competition";
import {test,expect,type Page} from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
test.beforeEach(async({page})=>{await page.route("**/api/v1/health",r=>r.fulfill({json:{status:"ok",mode:"competition",providerConfigured:true,adapter:"click-harbor-0.25.0"}}));await page.route("**/api/v1/competition/config",r=>r.fulfill({json:{...competition,mode:"competition"}}));});
async function auditNewView(page:Page){const result=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();expect(result.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))}))).toEqual([]);}
const task={id:"t1",title:"Coupon validation",family:"Business rules",difficulty:"medium",requirements:["Reject expired coupons"],referencePatch:"+reference",testPatch:"+test",checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass",detail:"Test fixture only"})),mutantsKilled:9,mutantsTotal:10,repeatsPassed:3,repeatsTotal:3,status:"accepted"};
const fixture={schemaVersion:1,runId:"test-run",repository:"https://github.com/acme/shop",commit:"a".repeat(40),tasks:[task,{...task,id:"t2",title:"Weak tests",mutantsKilled:2}],benchmarks:[{taskId:"t1",model:"test-model",outcome:"pass",durationMs:1000,costUsd:null}]};
async function load(page:Page){await page.goto("/#/validation");await page.getByLabel("Import evidence JSON").setInputFiles({name:"fixture.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(fixture))});await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();}
test("landing and repository registry",async({page})=>{await page.goto("/");await expect(page.getByRole("heading",{name:/Build better\s*coding tasks\.\s*Proven by execution\./i})).toBeVisible();await page.getByRole("link",{name:"Start with a repository"}).click();await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await expect(page.getByText("acme/shop",{exact:true})).toBeVisible();await page.reload();await expect(page.getByText("acme/shop",{exact:true})).toBeVisible();await page.goto("/#/factory");await expect(page.getByLabel("Repository revision")).toHaveValue("cf19179e8e2fd54c601378cec9e0d21bb12b6fb1");const download=page.waitForEvent("download");await page.getByRole("button",{name:"Export config"}).click();expect((await download).suggestedFilename()).toBe("codeforge-run-config.json");});
test("run API failure is displayed",async({page})=>{await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.route("**/api/v1/runs",route=>route.fulfill({status:503,contentType:"application/json",body:"{}"}));await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();await expect(page.getByRole("alert").filter({hasText:"HTTP 503"})).toBeVisible();});
test("import, filter, inspect, navigate and export",async({page})=>{await load(page);await page.getByLabel("Filter tasks").selectOption("eligible");await expect(page.getByText("Weak tests",{exact:true})).toHaveCount(0);await page.getByRole("button",{name:"Inspect",exact:true}).click();await expect(page.getByText("Reject expired coupons")).toBeVisible();await page.getByRole("button",{name:"Reference patch"}).click();await expect(page.getByText("+reference",{exact:true})).toBeVisible();await page.evaluate(()=>{location.hash="#/benchmarks"});await expect(page.getByRole("heading",{name:"test-model"})).toBeVisible();await page.evaluate(()=>{location.hash="#/diversity"});await expect(page.getByRole("heading",{name:"Family distribution"})).toBeVisible();await page.evaluate(()=>{location.hash="#/reports"});await expect(page.getByText("mutation threshold (1)")).toBeVisible();await page.evaluate(()=>{location.hash="#/exports"});await expect(page.getByRole("heading",{name:"Export review"})).toBeVisible();const d=page.waitForEvent("download");await page.getByRole("button",{name:"Export eligible records"}).click();expect((await d).suggestedFilename()).toBe("codeforge-eligible-evidence.json");});
test("malformed evidence rejected",async({page})=>{await page.goto("/#/validation");await page.getByLabel("Import evidence JSON").setInputFiles({name:"invalid.json",mimeType:"application/json",buffer:Buffer.from("{}")});await expect(page.getByRole("alert").filter({hasText:"Invalid CodeForge evidence schema"})).toBeVisible();});
test("all pages render without horizontal overflow",async({page})=>{for(const route of ["workspace","repositories","factory","validation","inspector","benchmarks","diversity","reports","exports","settings"]){await page.goto("/#/"+route);await expect(page.getByRole("heading",{level:1})).toBeVisible();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1)).toBeTruthy();}});

test("public repository inspection renders pinned source",async({page})=>{
 await page.route("https://api.github.com/repos/acme/shop/commits/main",r=>r.fulfill({json:{sha:"a".repeat(40)}}));
 await page.route("https://api.github.com/repos/acme/shop/git/trees/**",r=>r.fulfill({json:{tree:[{path:"src/main.py",type:"blob",size:12}],truncated:false}}));
 await page.route("https://api.github.com/repos/acme/shop/contents/**",r=>r.fulfill({json:{encoding:"base64",content:Buffer.from("print('ok')").toString("base64"),size:11}}));
 await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.getByRole("button",{name:"Inspect public source"}).click();await page.getByRole("button",{name:"src/main.py"}).click();await expect(page.getByText("print('ok')",{exact:true})).toBeVisible();
});
test("successful API run and evidence retrieval",async({page})=>{
 await page.route("**/api/v1/runs",r=>r.fulfill({json:{runId:"test-run"}}));
 await page.route("**/api/v1/runs/test-run/evidence",r=>r.fulfill({json:fixture}));
 await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();await page.getByRole("button",{name:"Fetch evidence"}).click();await expect(page.getByText("Evidence received. Open Validation lab to inspect.")).toBeVisible();await page.evaluate(()=>{location.hash="#/validation"});await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
});
test("settings clear evidence and confirm health",async({page})=>{
 await load(page);await page.evaluate(()=>{location.hash="#/settings"});await page.route("**/api/v1/health",r=>r.fulfill({json:{status:"ok",mode:"competition",providerConfigured:true,adapter:"click-harbor-0.25.0"}}));await page.getByRole("button",{name:"Check connection"}).click();await expect(page.getByText(/Backend health confirmed/)).toBeVisible();await page.getByLabel("Confirm clearing loaded evidence").check();await page.getByRole("button",{name:"Clear evidence session"}).click();await page.evaluate(()=>{location.hash="#/validation"});await expect(page.getByRole("heading",{name:"No run evidence loaded"})).toBeVisible();
});

test("redesign screenshots",async({page},testInfo)=>{
 test.setTimeout(120000);
 const routes=["","workspace","repositories","factory","validation","inspector","benchmarks","diversity","reports","exports","settings"];
 async function capture(prefix:string){for(const route of routes){
  await page.goto("/#/"+route);
  const main=route?page.locator(`main[data-route="${route}"]`):page.locator("#landing-main");
  await expect(main.getByRole("heading",{level:1})).toBeVisible();
  await page.evaluate(()=>document.fonts.ready);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),prefix+route+" viewport overflow").toBeTruthy();
  await page.screenshot({path:testInfo.outputPath(prefix+(route||"landing")+".png"),fullPage:true});
 }}
 await capture("");
 if(testInfo.project.name==="desktop"){await page.setViewportSize({width:820,height:1180});await capture("tablet-");}
});

test("project navigation reaches every workspace section",async({page},testInfo)=>{
 await page.goto("/#/workspace");
 const mobile=testInfo.project.name==="mobile";
 for(const label of ["Repositories","Task factory","Validation lab","Task inspector","Benchmarks","Diversity","Quality reports","Submission","Settings","Overview"]){
  if(mobile)await page.getByRole("button",{name:"Open menu"}).click();
  const nav=page.getByRole("navigation",{name:"Workspace navigation"});
  await nav.getByRole("link",{name:label,exact:true}).click();
  await expect(page.getByRole("heading",{level:1})).toBeVisible();
  if(mobile)await expect(page.getByRole("button",{name:"Open menu"})).toBeVisible();
 }
});
test("live generation summary reflects budget inputs",async({page})=>{await page.goto("/#/factory");await expect(page.getByLabel("Target task count")).toHaveValue("5");await expect(page.getByLabel("Target task count")).toHaveAttribute("readonly","");await page.getByLabel("Maximum tokens").fill("25000");await expect(page.getByText("25,000",{exact:true})).toBeVisible();});

test("populated workspaces visual review",async({page},testInfo)=>{
 await load(page);
 for(const route of ["validation","inspector","benchmarks","diversity","reports","exports","workspace"]){
  await page.evaluate(r=>{location.hash="#/"+r},route);
  await expect(page.locator(`main[data-route="${route}"]`).getByRole("heading",{level:1})).toBeVisible();
  await expect(page.locator(".source-bar").getByText("Imported JSON · unverified provenance",{exact:true})).toBeVisible();
  await page.screenshot({path:testInfo.outputPath("fixture-"+route+".png"),fullPage:true});
 }
});
test("keyboard skip link and navigation focus",async({page})=>{
 await page.goto("/#/workspace");
 await page.keyboard.press("Tab");
 const skip=page.getByRole("link",{name:"Skip to content"});
 await expect(skip).toBeFocused();
 await page.keyboard.press("Enter");
 await expect(page.locator("#main-content")).toBeFocused();
});

test("example walkthrough and gate outcome are clear",async({page})=>{
 await page.goto("/");await page.getByRole("button",{name:"Reference patch",exact:true}).click();await expect(page.getByText("if require_timezone and value.utcoffset() is None:",{exact:false})).toBeVisible();await page.getByRole("button",{name:"Independent tests",exact:true}).click();await expect(page.getByText("def test_naive_datetime_is_rejected():",{exact:false})).toBeVisible();
 await load(page);await page.getByLabel("Search tasks").fill("weak");await expect(page.getByText("Coupon validation",{exact:true})).toHaveCount(0);await expect(page.getByRole("row").filter({hasText:"Weak tests"}).getByText("Blocked",{exact:true})).toBeVisible();
});

test("task title and action stay readable on mobile",async({page})=>{
 await load(page);const row=page.getByRole("row").filter({hasText:"Coupon validation"});await expect(row.getByRole("button",{name:"Inspect"})).toBeVisible();const title=row.getByText("Coupon validation",{exact:true});const bounds=await title.boundingBox();expect(bounds?.width??0).toBeGreaterThan(75);
});

test("command palette navigates with keyboard and restores focus",async({page})=>{await page.goto("/#/workspace");await page.getByRole("button",{name:"Search workspace commands"}).click();await expect(page.getByRole("dialog")).toBeVisible();await auditNewView(page);await page.getByLabel("Search commands").fill("benchmark");await page.getByLabel("Search commands").press("Enter");await expect(page.getByRole("heading",{name:"Benchmark studio"})).toBeVisible();await page.getByRole("button",{name:"Search workspace commands"}).click();await page.keyboard.press("Escape");await expect(page.getByRole("dialog")).not.toBeVisible();await expect(page.getByRole("button",{name:"Search workspace commands"})).toBeFocused();});
test("structured patch is aligned and downloadable",async({page},testInfo)=>{const evidence={...fixture,tasks:[{...task,referencePatch:"@@ -1 +1 @@\n-old line\n+new line"}]};await page.goto("/#/validation");await page.getByLabel("Import evidence JSON").setInputFiles({name:"patch.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(evidence))});await page.getByRole("button",{name:"Inspect",exact:true}).click();await page.getByRole("button",{name:"Reference patch",exact:true}).click();await expect(page.getByRole("region",{name:"Side-by-side source differences"})).toBeVisible();await expect(page.getByText("new line",{exact:true})).toBeVisible();await auditNewView(page);await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:testInfo.outputPath("diff.png"),fullPage:true});await page.getByRole("button",{name:"Raw",exact:true}).click();await expect(page.locator(".code-view")).toContainText("+new line");const d=page.waitForEvent("download");await page.getByRole("button",{name:"Download",exact:true}).click();expect((await d).suggestedFilename()).toBe("reference.patch");});
test("run receipt survives navigation and status uses API only",async({page},testInfo)=>{await page.route("**/api/v1/runs",r=>r.fulfill({json:{runId:"monitor-run"}}));await page.route("**/api/v1/runs/monitor-run",r=>r.fulfill({json:{runId:"monitor-run",status:"running",stages:[{name:"repository",status:"passed",detail:"Pinned commit"}]}}));await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();await expect(page.getByRole("heading",{name:"Run timeline"})).toBeVisible();await page.goto("/#/workspace");await page.goto("/#/factory");await expect(page.getByText("Status not retrieved. No stage completion is assumed.")).toBeVisible();await page.getByRole("button",{name:"Refresh status"}).click();await expect(page.getByText("Pinned commit",{exact:true})).toBeVisible();await expect(page.getByText("Backend status: running",{exact:true})).toBeVisible();await auditNewView(page);await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:testInfo.outputPath("timeline.png"),fullPage:true});});
test("benchmark comparisons can restrict shared task IDs",async({page},testInfo)=>{const e={...fixture,benchmarks:[...fixture.benchmarks,{taskId:"t1",model:"second-model",outcome:"fail",durationMs:2000,costUsd:.01},{taskId:"t2",model:"second-model",outcome:"pass",durationMs:1000,costUsd:.02}]};await page.goto("/#/validation");await page.getByLabel("Import evidence JSON").setInputFiles({name:"bench.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(e))});await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();await page.evaluate(()=>{location.hash="#/benchmarks"});await expect(page.getByRole("heading",{name:"second-model"})).toBeVisible();await auditNewView(page);await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:testInfo.outputPath("benchmark.png"),fullPage:true});await page.getByLabel("Shared task IDs only").check();await expect(page.getByRole("img",{name:"0 passed, 1 failed, 0 errors"})).toBeVisible();});

test("status failure retains receipt for manual recovery",async({page})=>{await page.route("**/api/v1/runs",r=>r.fulfill({json:{runId:"recover-run"}}));await page.route("**/api/v1/runs/recover-run",r=>r.fulfill({status:503,json:{}}));await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();const response=page.waitForResponse(res=>res.url().endsWith("/api/v1/runs/recover-run")&&res.status()===503);await page.getByLabel("Refresh every 4 seconds").click();await response;await expect(page.getByRole("alert").filter({hasText:"HTTP 503"})).toBeVisible();await expect(page.getByLabel("Refresh every 4 seconds")).not.toBeChecked();await expect(page.getByRole("button",{name:"Fetch evidence"})).toBeEnabled();});

test("approved light product identity and actual evidence overview",async({page},testInfo)=>{
 await page.goto("/");
 await expect(page.getByLabel("Illustrative evaluation workflow")).toBeVisible();
 await expect(page.locator(".hero")).toHaveCSS("background-color","rgb(245, 243, 239)");
 await expect(page.locator(".hero-actions .primary")).toHaveCSS("background-color","rgb(118, 40, 64)");
 await page.screenshot({path:testInfo.outputPath("reference-landing.png"),fullPage:true});
 await load(page);
 await page.evaluate(()=>{location.hash="#/workspace"});
 await expect(page.getByRole("heading",{name:"Validation overview"})).toBeVisible();
 await expect(page.getByRole("img",{name:"1 of 2 tasks gate eligible"})).toBeVisible();
 await expect(page.getByRole("progressbar",{name:"Mutants detected"})).toHaveAttribute("value","11");
 await expect(page.getByRole("progressbar",{name:"Repeat executions"})).toHaveAttribute("value","6");
 await auditNewView(page);
 await page.screenshot({path:testInfo.outputPath("reference-workspace.png"),fullPage:true});
});

test("illustrative workflow is accessible and factory workflow is visible",async({page})=>{await page.goto("/");const preview=page.getByLabel("Illustrative evaluation workflow");await expect(preview).toBeVisible();await expect(preview.getByRole("listitem")).toHaveCount(5);await expect(preview.getByText("Methodology preview · no live execution results")).toBeVisible();await auditNewView(page);await page.goto("/#/factory");await expect(page.getByLabel("Generation workflow")).toBeVisible();await expect(page.getByLabel("Generation workflow").getByText("Configure",{exact:true})).toBeVisible();await expect(page.locator(".top-new")).toHaveCSS("background-color","rgb(118, 40, 64)");});

test("submission readiness is evidence-first without decorative artwork",async({page})=>{
 await load(page);await page.evaluate(()=>{location.hash="#/exports"});
 await expect(page.getByRole("heading",{name:"Package readiness"})).toBeVisible();
 await expect(page.getByText("1 of 5 target tasks client-gate eligible")).toBeVisible();
 await expect(page.getByText("Independent release approval required")).toBeVisible();
 await expect(page.locator(".submission-visual img")).toHaveCount(0);
 await expect(page.getByRole("button",{name:"Export eligible records"})).toBeEnabled();
 await auditNewView(page);
});
test("family chart differentiates failure from missing attempts",async({page})=>{
 const e={...fixture,tasks:[task,{...task,id:"t2",title:"Second family",family:"State transitions"}],benchmarks:[{taskId:"t1",model:"model-a",outcome:"pass",durationMs:1000,costUsd:null},{taskId:"t1",model:"model-b",outcome:"fail",durationMs:1000,costUsd:null},{taskId:"t2",model:"model-b",outcome:"error",durationMs:1000,costUsd:null}]};
 await page.goto("/#/validation");await page.getByLabel("Import evidence JSON").setInputFiles({name:"family.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(e))});await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/benchmarks"});
 await expect(page.getByRole("img",{name:"model-a · Business rules: 1/1 passed"})).toBeVisible();
 await expect(page.getByRole("img",{name:"model-b · Business rules: 0/1 passed"})).toBeVisible();
 await expect(page.getByRole("img",{name:"model-a · State transitions: no attempts"})).toBeVisible();
 await expect(page.getByRole("img",{name:"model-b · State transitions: 0/1 passed"})).toBeVisible();
 await page.getByLabel("Shared task IDs only").check();
 await expect(page.getByRole("img",{name:"model-b · State transitions: no attempts"})).toBeVisible();
 await auditNewView(page);
});

 test("editorial evaluation overview uses actual scoped records",async({page})=>{
 await load(page);await page.evaluate(()=>{location.hash="#/benchmarks"});
 const overview=page.getByLabel("Evaluation overview");await expect(overview).toBeVisible();
 const total=fixture.benchmarks.length,passed=fixture.benchmarks.filter(r=>r.outcome==="pass").length;
 await expect(overview.getByRole("img",{name:`Cumulative pass rate: ${passed} of ${total} attempts passed`})).toBeVisible();
 await expect(overview.getByText("Record order · not chronological performance")).toBeVisible();
 await auditNewView(page);
});

test("visible brand links expose the product name across responsive navigation",async({page},testInfo)=>{
 await page.goto("/");
 const landingBrand=page.locator(".site-nav").getByRole("link",{name:"CodeForge AI",exact:true});
 await expect(landingBrand).toHaveAccessibleName("CodeForge AI");
 await expect(landingBrand).toHaveAttribute("href","#/");
 await page.goto("/#/workspace");
 const expectedVisible=testInfo.project.name==="desktop"?".sidebar-brand":".top-brand";
 const expectedHidden=testInfo.project.name==="desktop"?".top-brand":".sidebar-brand";
 await expect(page.locator(expectedVisible)).toBeVisible();
 await expect(page.locator(expectedHidden)).toBeHidden();
 const visible=page.getByRole("link",{name:"CodeForge AI",exact:true});
 await expect(visible).toHaveCount(1);
 await expect(visible).toHaveAccessibleName("CodeForge AI");
 await expect(visible).toHaveAttribute("href","#/");
 await visible.click();
 await expect(page.getByRole("heading",{name:/Build better\s*coding tasks\.\s*Proven by execution\./i})).toBeVisible();
 await expect(landingBrand).toBeVisible();
});

test("landing defers execution tools until requested",async({page})=>{
 const loaded:string[]=[];
 page.on("request",request=>{if(/\/assets\/WorkbenchRoutes-[^/]+\.js$/.test(new URL(request.url()).pathname))loaded.push(request.url())});
 await page.goto("/");
 await expect(page.getByRole("heading",{name:/Build better/})).toBeVisible();
 expect(loaded).toHaveLength(0);
 await page.getByRole("link",{name:"Start with a repository"}).click();
 await expect(page.getByLabel("GitHub repository URL")).toBeVisible();
 expect(loaded).toHaveLength(1);
 await page.getByRole("link",{name:"CodeForge AI",exact:true}).click();
 await expect(page.getByRole("heading",{name:/Build better/})).toBeVisible();
 await page.getByRole("link",{name:"Start with a repository"}).click();
 await expect(page.getByLabel("GitHub repository URL")).toBeVisible();
 expect(loaded).toHaveLength(1);
});

 test("tablet drawer exposes every workspace section without scrolling tabs",async({page},testInfo)=>{
 test.skip(testInfo.project.name!=="desktop","Tablet coverage runs once on Chromium");
 await page.setViewportSize({width:820,height:1180});
 await page.goto("/#/workspace");
 const menu=page.getByRole("button",{name:"Open menu"});
 const nav=page.getByRole("navigation",{name:"Workspace navigation"});
 await expect(menu).toBeVisible();
 await expect(nav).toBeHidden();
 const links=[["Repositories","repositories"],["Task factory","factory"],["Validation lab","validation"],["Task inspector","inspector"],["Benchmarks","benchmarks"],["Diversity","diversity"],["Quality reports","reports"],["Submission","exports"],["Settings","settings"],["Overview","workspace"]] as const;
 for(const [label,route] of links){
  await menu.click();
  await expect(nav.getByRole("link")).toHaveCount(10);
  await nav.getByRole("link",{name:label,exact:true}).click();
  await expect(page.locator(`main[data-route="${route}"]`).getByRole("heading",{level:1})).toBeVisible();
  await expect(nav).toBeHidden();
  await expect(menu).toHaveAttribute("aria-expanded","false");
 }
 await menu.click();await expect(page.getByRole("button",{name:"Close menu"})).toHaveAttribute("aria-expanded","true");
 await expect(nav.getByRole("link",{name:"Overview",exact:true})).toHaveAttribute("aria-current","page");
 await auditNewView(page);
 await page.keyboard.press("Escape");await expect(nav).toBeHidden();await expect(menu).toBeVisible();
 await auditNewView(page);
 });

test("build-time landing renders before JavaScript and deep links suppress stale landing",async({page,browser},testInfo)=>{
 const response=await page.request.get("/");
 expect(response.ok()).toBeTruthy();
 const html=await response.text();
 expect(html).toContain('data-prerendered="landing"');
 expect(html).toContain('id="landing-main"');
 expect(html).toMatch(/rel="preload" as="font" type="font\/woff2" crossorigin href="\/assets\/manrope-latin-wght-normal-/);
 const context=await browser.newContext({baseURL:String(testInfo.project.use.baseURL??"http://127.0.0.1:4173"),javaScriptEnabled:false,viewport:page.viewportSize()??{width:1280,height:720}});
 try{
  const staticPage=await context.newPage();
  await staticPage.goto("/");
  await expect(staticPage.getByRole("heading",{name:/Build better\s*coding tasks\.\s*Proven by execution\./i})).toBeVisible();
  const artwork=staticPage.getByLabel("Illustrative evaluation workflow");
  await expect(artwork).toBeVisible();
  await expect(artwork.getByRole("listitem")).toHaveCount(5);
  await staticPage.goto("/#/workspace");
  await expect(staticPage.locator("#landing-main")).toBeHidden();
  await staticPage.goto("/#workspace");
  await expect(staticPage.locator("#landing-main")).toBeHidden();
  await staticPage.goto("/#/");
  await expect(staticPage.locator("#landing-main")).toBeVisible();
 }finally{await context.close()}
});
test("landing hydrates the real example and preserves navigation without React errors",async({page})=>{
 const errors:string[]=[];
 page.on("pageerror",error=>errors.push(error.message));
 page.on("console",message=>{if(message.type()==="error"&&/hydration|Minified React error|server rendered/i.test(message.text()))errors.push(message.text())});
 await page.goto("/");
 await page.getByRole("button",{name:"Reference patch",exact:true}).click();
 await expect(page.getByText("if require_timezone and value.utcoffset() is None:",{exact:false})).toBeVisible();
 await page.getByRole("button",{name:"Independent tests",exact:true}).click();
 await expect(page.getByText("def test_naive_datetime_is_rejected():",{exact:false})).toBeVisible();
 await page.getByRole("link",{name:"Start with a repository"}).click();
 await expect(page.getByLabel("GitHub repository URL")).toBeVisible();
 await expect(page.locator("#landing-main")).toHaveCount(0);
 await page.getByRole("link",{name:"CodeForge AI",exact:true}).click();
 await expect(page.getByRole("heading",{name:/Build better/})).toBeVisible();
 await expect(page.getByRole("button",{name:"Requirements",exact:true})).toHaveAttribute("aria-pressed","true");
 expect(errors).toEqual([]);
});

 test("execution cockpit reports only observed stages and keeps recovery context",async({page})=>{
  await page.route("**/api/v1/runs",r=>r.fulfill({json:{runId:"cockpit-run"}}));
  await page.route("**/api/v1/runs/cockpit-run",r=>r.fulfill({json:{runId:"cockpit-run",status:"running",stages:[{name:"repository",status:"passed",detail:"Pinned source"},{name:"requirements",status:"running",detail:"Screening candidate"}]}}));
  await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();
  const monitor=page.getByRole("region",{name:"Execution monitor"});await expect(monitor.getByText("Not checked",{exact:true})).toBeVisible();
  await monitor.getByRole("button",{name:"Refresh status"}).click();await expect(monitor.getByRole("progressbar",{name:"Passed execution stages"})).toHaveAttribute("value","1");
  await expect(monitor.getByText("1 / 6",{exact:true})).toBeVisible();await expect(monitor.getByText("Screening candidate",{exact:true})).toBeVisible();
  await page.route("**/api/v1/runs/cockpit-run",r=>r.fulfill({status:429,json:{}}));await monitor.getByRole("button",{name:"Refresh status"}).click();
  await expect(monitor.getByRole("alert")).toContainText("HTTP 429");await expect(monitor.getByText("1 / 6",{exact:true})).toBeVisible();await expect(page.getByRole("button",{name:"Fetch evidence"})).toBeEnabled();
 });

 test("read-only evidence recovers from bounded backend contention",async({page})=>{
  let reads=0;
  await page.route("**/api/v1/runs/test-run/evidence",r=>{reads++;return reads===1?r.fulfill({status:429,headers:{"Retry-After":"2"},json:{detail:"Evidence verification busy"}}):r.fulfill({json:fixture});});
  await page.goto("/#/validation");await page.getByLabel("Run ID").fill("test-run");await page.getByRole("button",{name:"Fetch",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible({timeout:10000});expect(reads).toBe(2);
 });
 test("generation is never retried automatically on 429",async({page})=>{
  let posts=0;await page.route("**/api/v1/runs",r=>{posts++;return r.fulfill({status:429,headers:{"Retry-After":"2"},json:{detail:"Run queue is full"}});});
  await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();
  await expect(page.getByRole("alert").filter({hasText:"HTTP 429"})).toBeVisible();expect(posts).toBe(1);
 });

 test("source explorer does not retain a removed repository preview",async({page})=>{
  await page.route("https://api.github.com/repos/acme/shop/commits/main",r=>r.fulfill({json:{sha:"a".repeat(40)}}));
  await page.route("https://api.github.com/repos/acme/shop/git/trees/**",r=>r.fulfill({json:{tree:[{path:"private-preview.py",type:"blob",size:12}],truncated:false}}));
  await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();
  await page.getByRole("button",{name:"Inspect public source"}).click();await expect(page.getByRole("button",{name:"private-preview.py"})).toBeVisible();
  await page.getByRole("button",{name:"Remove https://github.com/acme/shop at main"}).click();await expect(page.getByRole("button",{name:"private-preview.py"})).toHaveCount(0);await expect(page.getByText("Register a source above to inspect its files.")).toBeVisible();
 });

 test("inspector search and benchmark outcome filtering are functional",async({page})=>{
  await load(page);await page.evaluate(()=>{location.hash="#/inspector"});
  await page.getByLabel("Search task index").fill("Weak");await expect(page.getByRole("button",{name:/Weak tests/})).toBeVisible();await expect(page.getByRole("button",{name:/Coupon validation/})).toHaveCount(0);await page.getByRole("button",{name:/Weak tests/}).click();await expect(page.getByRole("heading",{name:"Weak tests"})).toBeVisible();
  await page.evaluate(()=>{location.hash="#/benchmarks"});await page.getByLabel("Filter outcome").selectOption("fail");await expect(page.getByText("0 of 1 attempt records in this scope")).toBeVisible();await expect(page.getByText("No matching attempts.")).toBeVisible();await page.getByLabel("Filter outcome").selectOption("pass");await expect(page.getByText("1 of 1 attempt records in this scope")).toBeVisible();
 });
 test("local privacy reset clears drafts and run receipt without server requests",async({page})=>{
  await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();
  await page.evaluate(()=>{sessionStorage.setItem("codeforge.last-run.v1","local-run");location.hash="#/settings"});
  let requests=0;await page.route("**/api/v1/**",r=>{requests++;return r.fulfill({status:500});});
  await expect(page.getByRole("button",{name:"Clear local workspace records"})).toBeDisabled();await page.getByLabel("Confirm clearing browser drafts and run receipt").check();await page.getByRole("button",{name:"Clear local workspace records"}).click();
  await expect(page.getByText("Local drafts and run receipt cleared from this workspace.")).toBeVisible();expect(await page.evaluate(()=>sessionStorage.getItem("codeforge.last-run.v1"))).toBeNull();expect(await page.evaluate(()=>localStorage.getItem("codeforge.drafts.v1"))).toBe("[]");expect(requests).toBe(0);
 });

 test("cold workbench entry resolves the route before rendering the application shell",async({page})=>{
  let release!:()=>void;
  const pending=new Promise<void>(resolve=>{release=resolve;});
  let requested=false;
  await page.route("**/assets/WorkbenchRoutes-*.js",async route=>{requested=true;await pending;await route.continue();});
  await page.goto("/#/factory",{waitUntil:"domcontentloaded"});
  try{
   await expect.poll(()=>requested).toBe(true);
   await expect(page.getByRole("status").filter({hasText:"Loading workspace…"})).toBeVisible();
   await expect(page.locator("#landing-main")).toHaveCount(0);
   await expect(page.locator("main[data-route=factory]")).toHaveCount(0);
  }finally{release();}
  await expect(page.getByRole("heading",{name:"Task factory",exact:true})).toBeVisible();
  await expect(page.getByText("Loading workspace…",{exact:true})).toHaveCount(0);
 });

// Every evidence page must use the same summary surface and preserve real values.
test("shared metric strip remains consistent across populated evidence views",async({page})=>{
 await load(page);
 for(const [route,label,count] of [["workspace","Run metrics",4],["validation","Validation metrics",3],["inspector","Task quality metrics",3],["benchmarks","Evaluation metrics",4],["diversity","Diversity metrics",3],["reports","Quality metrics",3]] as const){
  await page.evaluate(r=>{location.hash="#/"+r},route);
  const region=page.getByRole("region",{name:label,exact:true});
  await expect(region).toBeVisible();
  await expect(region.locator("article")).toHaveCount(count);
  await expect(region).toHaveCSS("background-color","rgb(250, 249, 246)");
  await expect(region.locator("article strong").first()).toHaveCSS("color","rgb(37, 36, 41)");
  expect(await region.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBeTruthy();
 }
});

test("compatibility scan uses pinned source paths without claiming universal execution",async({page})=>{
 await page.route("https://api.github.com/repos/acme/shop/commits/main",r=>r.fulfill({json:{sha:"a".repeat(40)}}));
 await page.route("https://api.github.com/repos/acme/shop/git/trees/**",r=>r.fulfill({json:{tree:["src/main.py","pyproject.toml","tests/conftest.py","src/index.ts","package.json","vitest.config.ts","vendor/main.cpp"].map(path=>({path,type:"blob",size:12})),truncated:false}}));
 await page.goto("/#/repositories");
 await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");
 await page.getByRole("button",{name:"Save repository draft"}).click();
 await page.getByRole("button",{name:"Inspect public source"}).click();
 const scan=page.getByRole("region",{name:"Repository compatibility",exact:true});
 await expect(scan.getByRole("heading",{name:"Compatibility scan"})).toBeVisible();
 for(const signal of ["Python","TypeScript","Python packaging","Node package manifest","pytest config or fixture","Vitest config"])await expect(scan.getByRole("cell",{name:signal,exact:true})).toBeVisible();
 await expect(scan.getByRole("cell",{name:"C++",exact:true})).toHaveCount(0);
 await expect(scan.getByText("Universal execution is not enabled for this repository.",{exact:false})).toBeVisible();
 await auditNewView(page);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1)).toBeTruthy();
});

test("manifest report reads pinned content, persists and exports actual declarations",async({page},testInfo)=>{
 const manifest=JSON.stringify({devDependencies:{vitest:"1",typescript:"5"},workspaces:["packages/*"]});
 await page.route("https://api.github.com/repos/acme/shop/commits/main",r=>r.fulfill({json:{sha:"a".repeat(40)}}));
 await page.route("https://api.github.com/repos/acme/shop/git/trees/**",r=>r.fulfill({json:{tree:[{path:"package.json",type:"blob",size:Buffer.byteLength(manifest)}],truncated:true}}));
 await page.route("https://api.github.com/repos/acme/shop/contents/**",r=>r.fulfill({json:{encoding:"base64",content:Buffer.from(manifest).toString("base64"),size:Buffer.byteLength(manifest)}}));
 await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.getByRole("button",{name:"Inspect public source"}).click();
 await expect(page.getByText("Partial source tree.",{exact:false})).toBeVisible();
 await page.getByRole("button",{name:"Inspect build manifests"}).click();
 const report=page.getByRole("region",{name:"Manifest compatibility report",exact:true});await expect(report).toBeVisible();await expect(report.getByText("Node package manifest, Node workspaces declared, TypeScript, Vitest",{exact:true})).toBeVisible();
 await expect(report.getByText("Partial coverage.",{exact:false})).toBeVisible();
 const d=page.waitForEvent("download");await report.getByRole("button",{name:"Download scan report"}).click();expect((await d).suggestedFilename()).toBe("codeforge-compatibility.json");
 await page.screenshot({path:testInfo.outputPath("repository-manifest-report.png"),fullPage:true});
 await page.reload();await expect(report.getByText("Saved historical scan",{exact:false})).toBeVisible();await auditNewView(page);
 const key="codeforge.scan.v1:https://github.com/acme/shop@main";
 expect(await page.evaluate(k=>localStorage.getItem(k),key)).not.toBeNull();
 await page.getByRole("button",{name:"Remove https://github.com/acme/shop at main"}).click();
 expect(await page.evaluate(k=>localStorage.getItem(k),key)).toBeNull();
 await page.evaluate(k=>{localStorage.setItem(k,"orphan");localStorage.setItem("unrelated-setting","retain")},key);
 await page.goto("/#/settings");await page.getByLabel("Confirm clearing browser drafts and run receipt").check();await page.getByRole("button",{name:"Clear local workspace records"}).click();
 expect(await page.evaluate(k=>localStorage.getItem(k),key)).toBeNull();expect(await page.evaluate(()=>localStorage.getItem("unrelated-setting"))).toBe("retain");
});

test("operating modes isolate planning from competition execution",async({page},testInfo)=>{
 const writes:string[]=[];await page.route("**/api/v1/runs**",r=>{if(r.request().method()==="POST")writes.push(r.request().url());return r.fulfill({json:{runs:[]}})});
 await page.goto("/#/factory");await page.getByRole("button",{name:"Universal Mode",exact:true}).click();await expect(page.getByRole("link",{name:"Register a repository"})).toBeVisible();await expect(page.getByRole("button",{name:"Start run"})).toHaveCount(0);
 await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.goto("/#/factory");await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Universal Mode",exact:true}).click();await expect(page.getByRole("button",{name:"Start run"})).toHaveCount(0);await expect(page.getByRole("region",{name:"Execution monitor"})).toHaveCount(0);
 await page.getByLabel("Target task count").fill("8");await page.getByLabel("Difficulty").selectOption("hard");const downloaded=page.waitForEvent("download");await page.getByRole("button",{name:"Export universal plan"}).click();const file=await downloaded;expect(file.suggestedFilename()).toBe("codeforge-universal-plan.json");const stream=await file.createReadStream();const chunks:Buffer[]=[];for await(const chunk of stream!)chunks.push(Buffer.from(chunk));expect(JSON.parse(Buffer.concat(chunks).toString())).toMatchObject({schemaVersion:1,mode:"universal",execution:"planning-only",difficulty:"hard",config:{repository:"https://github.com/acme/shop",ref:"main",count:8}});await auditNewView(page);expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1)).toBeTruthy();await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:testInfo.outputPath("universal-planning.png"),fullPage:true});
 await page.getByRole("button",{name:"Competition Mode",exact:true}).click();await expect(page.getByLabel("Repository revision")).toHaveValue(competition.ref);await expect(page.getByLabel("Target task count")).toHaveValue("5");await expect(page.getByLabel("Authorize this run and its provider budget")).not.toBeChecked();await expect(page.getByRole("button",{name:"Start run"})).toBeDisabled();expect(writes).toEqual([]);await page.reload();await expect(page.getByRole("button",{name:"Competition Mode",exact:true})).toHaveAttribute("aria-pressed","true");
});

test("universal execution selects adapter and free model without competition writes",async({page})=>{
 await page.route("**/api/v1/health",r=>r.fulfill({json:{status:"ok",mode:"development",providerConfigured:true,adapter:"python-unittest-v1"}}));
 const competitionWrites:string[]=[];await page.route("**/api/v1/runs",r=>{if(r.request().method()==="POST")competitionWrites.push(r.request().url());return r.fulfill({json:{runs:[]}})});
 const requests:unknown[]=[];await page.route("**/api/v1/universal/runs",r=>{requests.push(r.request().postDataJSON());return r.fulfill({json:{runId:"universal-run"}})});
 await page.route("**/api/v1/runs/universal-run/evidence",r=>r.fulfill({json:{...fixture,runId:"universal-run",provenance:{adapter:"java-junit-v1",requested:8}}}));
 await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.goto("/#/factory");
 await page.getByRole("button",{name:"Universal Mode",exact:true}).click();
 await expect(page.getByRole("button",{name:"Start universal run"})).toBeDisabled();
 await expect(page.getByRole("combobox",{name:"Adapter",exact:true})).toBeVisible();await page.getByLabel("Adapter",{exact:true}).selectOption("java-junit-v1");await page.getByLabel("Named free model (optional)").fill("vendor/model:free");
 await page.getByLabel("Target task count").fill("8");await page.getByLabel("Authorize universal execution budget").check();await page.getByRole("button",{name:"Start universal run"}).click();
 await expect(page.getByRole("region",{name:"Execution monitor"})).toBeVisible();
 expect(requests).toHaveLength(1);expect(requests[0]).toMatchObject({adapter:"java-junit-v1",model:"vendor/model:free",count:8,authorized:true});
 await page.getByRole("button",{name:"Fetch evidence"}).click();await expect(page.getByText("Evidence received. Open Validation lab to inspect.")).toBeVisible();
 await page.getByRole("button",{name:"Competition Mode",exact:true}).click();await expect(page.getByRole("region",{name:"Execution monitor"})).toHaveCount(0);
 await page.getByRole("button",{name:"Universal Mode",exact:true}).click();await expect(page.getByRole("region",{name:"Execution monitor"})).toBeVisible();
 await auditNewView(page);await page.evaluate(()=>{location.hash="#/exports"});await expect(page.getByText("Universal evidence readiness")).toBeVisible();await expect(page.getByText(/of 8 target tasks/)).toBeVisible();expect(competitionWrites).toEqual([]);
});

test("private dataset selection and non-inference readiness diagnostics",async({page})=>{
 await load(page);await page.evaluate(()=>{location.hash="#/exports"});
 await expect(page.getByRole("combobox",{name:"Dataset family",exact:true})).toBeVisible();
 await page.getByRole("combobox",{name:"Difficulty",exact:true}).selectOption("hard");
 await expect(page.getByRole("button",{name:"Export selected dataset"})).toBeDisabled();
 await page.getByRole("combobox",{name:"Difficulty",exact:true}).selectOption("all");
 const download=page.waitForEvent("download");await page.getByRole("button",{name:"Export selected dataset"}).click();
 expect((await download).suggestedFilename()).toBe("codeforge-private-dataset.json");
 await page.evaluate(()=>{location.hash="#/settings"});
 await page.route("**/api/v1/readiness",r=>r.fulfill({status:503,json:{status:"not_ready",checks:{database:true,artifactStorage:true,git:true,docker:false,providerConfiguration:true,harbor:true},providerConnectivity:"not_checked"}}));
 await page.getByRole("button",{name:"Check host readiness"}).click();
 await expect(page.getByText("Host preflight blocked",{exact:true})).toBeVisible();
 await expect(page.getByText("Provider connectivity not checked. No model calls made.")).toBeVisible();
});

test("locked static icons render from the same-origin asset",async({page})=>{
 await page.goto("/");
 const use=page.locator("svg.lucide-arrow-right use").first();
 await expect(use).toBeVisible();
 const href=await use.getAttribute("href");
 expect(href).toMatch(/^\/assets\/codeforge-icons-[a-f0-9]{16}\.svg#ArrowRight$/);
 const response=await page.request.get(href!.split("#")[0]!);
 expect(response.ok()).toBe(true);
 expect(response.headers()["content-type"]).toContain("image/svg+xml");
 expect(await response.text()).toContain('<symbol id="ArrowRight"');
 await expect.poll(()=>use.evaluate(el=>(el as SVGGraphicsElement).getBBox().width)).toBeGreaterThan(0);
});

test("Universal trace displays observed associations and does not invent missing mappings",async({page})=>{
 const mapped={...task,traceability:{status:"mapped",requirements:[{requirement:1,tests:["case-1"],baselineFailures:1,referencePassed:true,mutationsDetected:9}]}};
 await page.goto("/#/validation");
 await page.getByLabel("Import evidence JSON").setInputFiles({name:"trace.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({...fixture,tasks:[mapped,fixture.tasks[1]]}))});
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/inspector"});
 await page.getByRole("button",{name:/Coupon validation/}).click();
 await expect(page.getByRole("heading",{name:"Universal requirement trace"})).toBeVisible();
 await expect(page.getByText("R1 · case-1",{exact:true})).toBeVisible();
 await expect(page.getByText(/Baseline failures: 1.*Variants detected: 9\/10/)).toBeVisible();
 await auditNewView(page);
 await page.getByRole("button",{name:/Weak tests/}).click();
 await expect(page.getByText("Universal mapping unavailable or incomplete. No association is inferred.")).toBeVisible();
 await expect(page.getByRole("heading",{name:"Universal requirement trace"})).toHaveCount(0);
});

test("Universal benchmark report binds to task passports and displays equal-budget attempts",async({page})=>{
 const passport={referenceSha256:"b".repeat(64),testSha256:"c".repeat(64)};
 const t={...task,passport};
 const e={...fixture,tasks:[t],provenance:{adapter:"python-unittest-v1"},benchmarks:[]};
 const budget={tokens:1000,seconds:60};
 const a={taskId:t.id,model:"solver-a",providerModel:"fixture-a",repetition:1,outcome:"pass",category:"all_requirements_passed",reward:1,tokens:100,durationMs:100,costUsd:0,fixture:true,budget,promptSha256:"e".repeat(64)};
 const report={kind:"universal-benchmark-v1",schemaVersion:1,source_run_id:e.runId,repository:e.repository,base_commit:e.commit,adapter:e.provenance.adapter,fixture:true,source_evidence_sha256:"d".repeat(64),tasks:[t.id],models:["solver-a","solver-b"],model_identities:{"solver-a":"fixture-a","solver-b":"fixture-b"},task_bindings:{[t.id]:passport},task_specs:{[t.id]:[t.title,t.family,t.difficulty,t.requirements]},budget_per_attempt:budget,repetitions:1,expected_attempts:2,records:[a,{...a,model:"solver-b",providerModel:"fixture-b"}]};
 await page.goto("/#/validation");
 await page.getByLabel("Import evidence JSON").setInputFiles({name:"universal.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(e))});
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/benchmarks"});
 await page.getByLabel("Import benchmark JSON").setInputFiles({name:"benchmark.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(report))});
 await expect(page.getByText(/Run and task passport identifiers match/)).toBeVisible();
 await expect(page.getByText(/Fixture benchmark · not live model performance/)).toBeVisible();
 await expect(page.getByRole("heading",{name:"solver-a"})).toBeVisible();
 await expect(page.getByRole("heading",{name:"solver-b"})).toBeVisible();
 await auditNewView(page);
 await page.getByLabel("Import benchmark JSON").setInputFiles({name:"wrong.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({...report,source_run_id:"different"}))});
 await expect(page.getByRole("alert")).toContainText("identity");
});
