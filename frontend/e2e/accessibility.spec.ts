import {test,expect} from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
test("WCAG A/AA automated accessibility sweep",async({page},testInfo)=>{
 test.setTimeout(120000);
 const findings:unknown[]=[];
 for(const route of ["","workspace","repositories","factory","validation","inspector","benchmarks","diversity","reports","exports","settings"]){
  await page.goto("/#/"+route);await expect((route?page.locator(`main[data-route="${route}"]`):page.locator("#landing-main")).getByRole("heading",{level:1})).toBeVisible();await page.evaluate(()=>document.fonts.ready);
  const result=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();
  for(const v of result.violations)findings.push({route,id:v.id,impact:v.impact,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))});
 }
 await page.goto("/#/validation");
 const task={id:"audit-task",title:"Coupon validation",family:"Business rules",difficulty:"medium",requirements:["Reject expired coupons"],referencePatch:"+reference",testPatch:"+test",checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass",detail:"Test fixture"})),mutantsKilled:9,mutantsTotal:10,repeatsPassed:3,repeatsTotal:3,status:"accepted"};
 const fixture={schemaVersion:1,runId:"audit-run",repository:"https://github.com/acme/shop",commit:"a".repeat(40),tasks:[task,{...task,id:"blocked-task",title:"Weak tests",mutantsKilled:2}],benchmarks:[{taskId:"audit-task",model:"test-model",outcome:"pass",durationMs:1000,costUsd:null}]};
 await page.getByLabel("Import evidence JSON").setInputFiles({name:"audit-fixture.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(fixture))});
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 for(const route of ["validation","inspector","benchmarks","diversity","reports","exports","workspace"]){
  await page.evaluate(r=>{location.hash="#/"+r},route);
  await expect(page.locator(`main[data-route="${route}"]`).getByRole("heading",{level:1})).toBeVisible();
  await expect(page.locator(".source-bar")).toBeVisible();
  await page.waitForFunction(r=>location.hash==="#/"+r,route);
  const result=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();
  for(const v of result.violations)findings.push({route:"populated/"+route,id:v.id,impact:v.impact,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))});
 }
 await testInfo.attach("axe-results",{body:JSON.stringify(findings,null,2),contentType:"application/json"});
 expect(findings,JSON.stringify(findings,null,2)).toEqual([]);
});

// Regression for the Lighthouse heading-order audit on shared empty states.
test("empty evidence views preserve the heading hierarchy",async({page})=>{
 for(const route of ["inspector","diversity","reports","exports","benchmarks"]){
  await page.goto("/#/"+route);
  const main=page.locator(`main[data-route="${route}"]`);
  await expect(main.getByRole("heading",{level:1})).toBeVisible();
  await expect(main.locator(".evidence-empty").getByRole("heading",{level:2})).toBeVisible();
  const result=await new AxeBuilder({page}).withRules(["heading-order"]).analyze();
  expect(result.violations,route).toEqual([]);
 }
});
