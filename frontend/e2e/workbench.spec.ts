import {test,expect,type Page} from "@playwright/test";
const task={id:"t1",title:"Coupon validation",family:"Business rules",difficulty:"medium",requirements:["Reject expired coupons"],referencePatch:"+reference",testPatch:"+test",checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass",detail:"Test fixture only"})),mutantsKilled:9,mutantsTotal:10,repeatsPassed:3,repeatsTotal:3,status:"accepted"};
const fixture={schemaVersion:1,runId:"test-run",repository:"https://github.com/acme/shop",commit:"a".repeat(40),tasks:[task,{...task,id:"t2",title:"Weak tests",mutantsKilled:2}],benchmarks:[{taskId:"t1",model:"test-model",outcome:"pass",durationMs:1000,costUsd:null}]};
async function load(page:Page){await page.goto("/#/validation");await page.getByLabel("Import evidence JSON").setInputFiles({name:"fixture.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(fixture))});await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();}
test("landing and repository registry",async({page})=>{await page.goto("/");await expect(page.getByRole("heading",{name:/Build tasks\.?\s*Prove every one/i})).toBeVisible();await page.getByRole("link",{name:"Start with a repository"}).click();await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await expect(page.getByText("acme/shop",{exact:true})).toBeVisible();await page.reload();await expect(page.getByText("acme/shop",{exact:true})).toBeVisible();await page.goto("/#/factory");await expect(page.getByLabel("Repository revision")).toContainText("acme/shop");const download=page.waitForEvent("download");await page.getByRole("button",{name:"Export config"}).click();expect((await download).suggestedFilename()).toBe("codeforge-run-config.json");});
test("run API failure is displayed",async({page})=>{await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.route("**/api/v1/runs",route=>route.fulfill({status:503,contentType:"application/json",body:"{}"}));await page.goto("/#/factory");await page.getByRole("button",{name:"Start run"}).click();await expect(page.getByRole("alert").filter({hasText:"HTTP 503"})).toBeVisible();});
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
 await page.goto("/#/repositories");await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shop");await page.getByRole("button",{name:"Save repository draft"}).click();await page.goto("/#/factory");await page.getByRole("button",{name:"Start run"}).click();await page.getByRole("button",{name:"Fetch evidence"}).click();await expect(page.getByText("Evidence received. Open Validation lab to inspect.")).toBeVisible();await page.evaluate(()=>{location.hash="#/validation"});await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
});
test("settings clear evidence and confirm health",async({page})=>{
 await load(page);await page.evaluate(()=>{location.hash="#/settings"});await page.route("**/api/v1/health",r=>r.fulfill({json:{status:"ok"}}));await page.getByRole("button",{name:"Check connection"}).click();await expect(page.getByText("Backend health confirmed")).toBeVisible();await page.getByLabel("Confirm clearing loaded evidence").check();await page.getByRole("button",{name:"Clear evidence session"}).click();await page.evaluate(()=>{location.hash="#/validation"});await expect(page.getByRole("heading",{name:"No run evidence loaded"})).toBeVisible();
});

test("redesign screenshots",async({page},testInfo)=>{for(const route of ["","workspace","factory","validation"]){await page.goto("/#/"+route);await expect(page.getByRole("heading",{level:1})).toBeVisible();await page.screenshot({path:testInfo.outputPath((route||"landing")+".png"),fullPage:true});}});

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
test("live generation summary reflects budget inputs",async({page})=>{await page.goto("/#/factory");await page.getByLabel("Target task count").fill("12");await expect(page.getByText("12",{exact:true})).toBeVisible();await page.getByLabel("Maximum tokens").fill("25000");await expect(page.getByText("25,000",{exact:true})).toBeVisible();});

test("populated workspaces visual review",async({page},testInfo)=>{
 await load(page);
 for(const route of ["validation","inspector","benchmarks","diversity","reports","exports","workspace"]){
  await page.evaluate(r=>{location.hash="#/"+r},route);
  await expect(page.getByRole("heading",{level:1})).toBeVisible();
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
 await page.goto("/");await page.getByRole("button",{name:"Reference patch",exact:true}).click();await expect(page.getByText("def apply_coupon(cart, coupon):",{exact:false})).toBeVisible();await page.getByRole("button",{name:"Independent tests",exact:true}).click();await expect(page.getByText("def test_expired_coupon_is_rejected():",{exact:false})).toBeVisible();
 await load(page);await page.getByLabel("Search tasks").fill("weak");await expect(page.getByText("Coupon validation",{exact:true})).toHaveCount(0);await expect(page.getByRole("row").filter({hasText:"Weak tests"}).getByText("Blocked",{exact:true})).toBeVisible();
});

test("task title and action stay readable on mobile",async({page})=>{
 await load(page);const row=page.getByRole("row").filter({hasText:"Coupon validation"});await expect(row.getByRole("button",{name:"Inspect"})).toBeVisible();const title=row.getByText("Coupon validation",{exact:true});const bounds=await title.boundingBox();expect(bounds?.width??0).toBeGreaterThan(75);
});
