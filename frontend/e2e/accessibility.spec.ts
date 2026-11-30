import {test,expect} from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
test("WCAG A/AA automated accessibility sweep",async({page},testInfo)=>{
 test.setTimeout(120000);
 const findings:unknown[]=[];
 for(const route of ["","workspace","repositories","factory","validation","inspector","benchmarks","diversity","reports","exports","settings"]){
  await page.goto("/#/"+route);await expect(page.getByRole("heading",{level:1})).toBeVisible();await page.evaluate(()=>document.fonts.ready);
  const result=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();
  for(const v of result.violations)findings.push({route,id:v.id,impact:v.impact,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))});
 }
 await testInfo.attach("axe-results",{body:JSON.stringify(findings,null,2),contentType:"application/json"});
 expect(findings,JSON.stringify(findings,null,2)).toEqual([]);
});
