import {describe,it,expect} from "vitest";
import {traceMatrix,mutationMatrix,efficiency,usageSummary,releaseChecklist} from "./analytics";
import type {Passport,Audit} from "../pipeline/competition";
import type {BenchmarkAttempt} from "./benchmark";
const feat=(passed:string[],failed:string[])=>({reward:failed.length?0:1,feature:{ids:["a","b"],passed,failed}});
const p={requirements:["First","Second"],traceability:[{requirement:1,tests:["a"],nop_failed:true,oracle_passed:true},{requirement:2,tests:["b"],nop_failed:true,oracle_passed:true}],nop:feat([],["a","b"]),oracle:feat(["a","b"],[]),mutations:[{killed:true,trial:feat(["b"],["a"])},{killed:true,trial:feat(["a"],["b"])},{killed:true,trial:feat([],["a","b"])}]} as Passport;
describe("evidence analytics",()=>{
 it("maps real requirements and mutation outcomes",()=>{
  expect(traceMatrix(p).requirements[1]).toMatchObject({text:"Second",tests:["b"],verified:true});
  expect(mutationMatrix(p)?.tests[0]).toEqual({test:"a",cells:["detected","passed","detected"],detected:2});
 });
 it("does not invent matrix cells for old or inconsistent evidence",()=>{
  expect(mutationMatrix({...p,oracle:{reward:1}})).toBeNull();
  expect(mutationMatrix({...p,oracle:{reward:1,feature:{...feat(["a","b"],[]).feature,invalid:["a"]}}})).toBeNull();
  expect(mutationMatrix({...p,oracle:{reward:1,feature:{...feat(["a","b"],[]).feature,skipped:[]}}})).not.toBeNull();
  expect(mutationMatrix({...p,mutations:[{killed:true}]})).toBeNull();
  expect(mutationMatrix({...p,traceability:p.traceability.slice(0,1)})).toBeNull();
  expect(traceMatrix({...p,traceability:[]}).requirements.every(r=>!r.verified)).toBe(true);
  expect(mutationMatrix({...p,mutations:[{killed:true,trial:feat(["a","b"],[])}]})).toBeNull();
  expect(mutationMatrix({...p,mutations:[...p.mutations.slice(0,2),{killed:true,trial:feat(["a","b"],[])}]})).toBeNull();
 });
 it("uses all attempt consumption and avoids false zero cost",()=>{
  const row={model:"x",outcome:"pass",tokens:100,costUsd:0.02} as BenchmarkAttempt;
  expect(efficiency([row,{...row,outcome:"fail",tokens:50,costUsd:null}])[0]).toMatchObject({tokens:150,tokensPerPass:150,cost:null,costPerPass:null,knownCost:1});
  expect(efficiency([{...row,outcome:"error"}])[0]).toMatchObject({tokensPerPass:null,costPerPass:null,interval:null});
  expect(efficiency([row])[0]?.costPerPass).toBe(.02);
 });
 it("groups usage by role and distinguishes unknown from free",()=>{
  expect(usageSummary([{role:"review",total_tokens:20,cost_usd:0},{role:"review",total_tokens:30,cost_usd:null},{}])).toMatchObject([{role:"review",totalTokens:50,totalCost:null,costRecords:1},{role:"Unclassified",totalTokens:null,totalCost:null}]);
 });
 it("never marks submission approval from a package report",()=>{
  const a={verified:5,distinctRequirementScreen:true,fivePackageGate:true,fixtureOnly:true} as Audit;
  expect(releaseChecklist(a).map(x=>x.state)).toEqual(["passed","passed","passed","pending","pending"]);
 });
});
