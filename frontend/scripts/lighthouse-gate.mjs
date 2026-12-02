import {readFile} from "node:fs/promises";
const failures=[];
for(const route of ["landing","workspace","repositories","factory","validation","inspector","benchmarks","diversity","reports","exports","settings"]){
 const report=JSON.parse(await readFile("test-results/lighthouse/"+route+".json","utf8"));
 const scores=Object.fromEntries(Object.entries(report.categories).map(([key,category])=>[key,Math.round(category.score*100)]));
 console.log("LIGHTHOUSE",route,JSON.stringify(scores));
 if(scores.performance<95||scores.accessibility<100||scores["best-practices"]<100){
  failures.push(route);
  for(const category of ["accessibility","best-practices"]){
   for(const ref of report.categories[category].auditRefs){
    const audit=report.audits[ref.id];
    if(ref.weight>0&&typeof audit?.score==="number"&&audit.score<1){
     console.error("LIGHTHOUSE_AUDIT_FAILURE",route,ref.id,JSON.stringify((audit.details?.items??[]).map(item=>({selector:item.node?.selector,explanation:item.node?.explanation}))));
    }
   }
  }
 }
}
if(failures.length)throw new Error("Lighthouse release threshold not met for "+failures.join(", "));
