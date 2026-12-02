import {record,type Audit,type Passport} from "../pipeline/competition";
import type {BenchmarkAttempt} from "./benchmark";
import {wilson95} from "./intelligence";

const strings=(v:unknown):v is string[]=>Array.isArray(v)&&v.every(x=>typeof x==="string"&&x.length>0)&&new Set(v).size===v.length;
const amount=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>=0;
const count=(v:unknown):v is number=>amount(v)&&Number.isSafeInteger(v);
function trialFeature(v:unknown){
 if(!record(v)||!record(v.feature)||!strings(v.feature.ids)||!strings(v.feature.passed)||!strings(v.feature.failed))return null;
 const ids=v.feature.ids,passed=v.feature.passed,failed=v.feature.failed;
 if(["invalid","skipped","nonassertion"].some(k=>Object.hasOwn(v.feature as Record<string,unknown>,k)&&(!Array.isArray((v.feature as Record<string,unknown>)[k])||((v.feature as Record<string,unknown>)[k] as unknown[]).length>0)))return null;
 if(passed.some(t=>!ids.includes(t)||failed.includes(t))||failed.some(t=>!ids.includes(t))||passed.length+failed.length!==ids.length)return null;
 return {ids,passed,failed};
}
export function traceMatrix(p:Passport){
 const tests=[...new Set(p.traceability.flatMap(t=>t.tests))].sort();
 return {tests,requirements:p.requirements.map((text,i)=>{
  const rows=p.traceability.filter(t=>t.requirement===i+1);
  const mapped=rows.length===1?rows[0]!.tests:[];
  return {index:i+1,text,tests:mapped,verified:rows.length===1&&mapped.length>0&&rows[0]!.nop_failed&&rows[0]!.oracle_passed};
 })};
}
export function mutationMatrix(p:Passport){
 if(p.mutations.length!==3)return null;
 const ref=trialFeature(p.oracle),nop=trialFeature(p.nop);
 if(!ref||!nop||!ref.ids.length||ref.failed.length||nop.passed.length||nop.ids.length!==ref.ids.length||!ref.ids.every(t=>nop.ids.includes(t)))return null;
 const trace=traceMatrix(p);
 if(trace.tests.length!==ref.ids.length||!ref.ids.every(t=>trace.tests.includes(t))||trace.requirements.some(r=>!r.verified))return null;
 const variants=p.mutations.map((m,i)=>{
  const trial=trialFeature(m.trial);
  if(!trial||trial.ids.length!==ref.ids.length||!ref.ids.every(t=>trial.ids.includes(t))||m.killed!==true||!trial.failed.length)return null;
  return {label:"Variant "+(i+1),failed:trial.failed,passed:trial.passed};
 });
 if(variants.some(v=>v===null))return null;
 const complete=variants.filter(v=>v!==null);
 return {variants:complete,tests:ref.ids.map(test=>({test,cells:complete.map(v=>v.failed.includes(test)?"detected":"passed"),detected:complete.filter(v=>v.failed.includes(test)).length}))};
}
export function efficiency(rows:BenchmarkAttempt[]){
 return [...new Set(rows.map(r=>r.model))].sort().map(model=>{
  const group=rows.filter(r=>r.model===model),passed=group.filter(r=>r.outcome==="pass").length,valid=group.filter(r=>r.outcome!=="error").length;
  const tokens=group.reduce((n,r)=>n+r.tokens,0),knownCost=group.filter(r=>r.costUsd!==null).length,cost=knownCost===group.length?group.reduce((n,r)=>n+(r.costUsd??0),0):null;
  return {model,attempts:group.length,passed,valid,tokens,knownCost,cost,tokensPerPass:passed?tokens/passed:null,costPerPass:passed&&cost!==null?cost/passed:null,interval:wilson95(passed,valid)};
 });
}
export function usageSummary(entries:unknown[]){
 const groups=new Map<string,{role:string;calls:number;tokenRecords:number;tokens:number;costRecords:number;cost:number}>();
 for(const item of entries){
  const v=record(item)?item:{};
  const role=typeof v.role==="string"&&v.role.trim()?v.role:"Unclassified";
  const g=groups.get(role)??{role,calls:0,tokenRecords:0,tokens:0,costRecords:0,cost:0};
  g.calls++;
  if(count(v.total_tokens)){g.tokens+=v.total_tokens;g.tokenRecords++;}
  if(amount(v.cost_usd)){g.cost+=v.cost_usd;g.costRecords++;}
  groups.set(role,g);
 }
 return [...groups.values()].map(g=>({...g,totalTokens:g.tokenRecords===g.calls?g.tokens:null,totalCost:g.costRecords===g.calls?g.cost:null})).sort((a,b)=>b.tokens-a.tokens||a.role.localeCompare(b.role));
}
export function releaseChecklist(a:Audit){
 return [{label:"Five packages verified",state:a.verified===5?"passed":"blocked",detail:a.verified+"/5 verified"},
 {label:"Distinct requirement screen",state:a.distinctRequirementScreen?"passed":"blocked",detail:"Heuristic diversity screen"},
 {label:"Harbor package gate",state:a.fivePackageGate?"passed":"blocked",detail:"Server rechecks stored trials"},
 {label:"Live evidence and independent review",state:"pending",detail:a.fixtureOnly?"Fixture source; live evidence required":"Not established by this report"},
 {label:"Submission approval",state:"pending",detail:"Independent final review required"}];
}
