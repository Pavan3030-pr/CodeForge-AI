import {describe,it,expect} from "vitest";
import {diversitySignals,recommendations,attemptDiagnostics,rejectionDetails,calibrateReport,wilson95} from "./intelligence";
import type {Task} from "./model";
import type {BenchmarkReport,BenchmarkAttempt} from "./benchmark";
const task:Task={id:"a",title:"Option",family:"Business rules",difficulty:"hard",requirements:["The parser must permit option 2","Retain output"],referencePatch:"+ref",testPatch:"+test",checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass",detail:"fixture"})),mutantsKilled:3,mutantsTotal:3,repeatsPassed:3,repeatsTotal:3,status:"accepted"};
const attempt=(model:string,repetition:number,outcome:BenchmarkAttempt["outcome"]):BenchmarkAttempt=>({taskId:"a",model,providerModel:model,repetition,outcome,category:"fixture",reward:outcome==="pass"?1:outcome==="fail"?0:null,tokens:100,fixture:false,budget:{tokens:1000,seconds:60},durationMs:5,costUsd:null});
const report:BenchmarkReport={rows:["x","y"].flatMap(m=>[1,2,3].map(n=>attempt(m,n,"pass"))),expected:6,fixture:false,manifestHash:"a".repeat(64),budget:{tokens:1000,seconds:60},repetitions:3,bound:true,taskIds:["a"],modelIds:["x","y"]};
describe("advanced intelligence",()=>{
 it("flags normalized paraphrases without equating unrelated behavior",()=>{
  const pairs=diversitySignals([task,{...task,id:"b",requirements:["Allow parser option 2","Preserve the output"]},{...task,id:"c",requirements:["Reject invalid timezone"]}]);
  expect(pairs).toHaveLength(3);expect(pairs[0]).toMatchObject({left:"a",right:"b",flag:true});expect(pairs.filter(p=>p.flag)).toHaveLength(1);
  expect(diversitySignals(Array.from({length:51},(_,i)=>({...task,id:String(i)})))).toHaveLength(1225);
 });
 it("returns concrete gate actions and pending state",()=>{
  expect(recommendations([task])).toEqual([]);
  expect(recommendations([{...task,mutantsKilled:0}])[0]?.action).toMatch(/discriminating/);
  expect(recommendations([{...task,status:"pending"}])[0]?.issue).toBe("reported status");
 });
 it("counts attempt phases without inventing missing status",()=>expect(attemptDiagnostics([{phase:"novelty",status:"rejected"},{phase:"accepted",status:"accepted"},{}])).toEqual([{phase:"novelty",accepted:0,rejected:1,unknown:0},{phase:"accepted",accepted:1,rejected:0,unknown:0},{phase:"unclassified",accepted:0,rejected:0,unknown:1}]));
 it("calibrates a complete bound report and exposes uncertainty",()=>{
  expect(calibrateReport(report,[task])[0]).toMatchObject({observed:"easy",declared:"hard",valid:6,rate:1,reason:null});
  expect(wilson95(6,6)?.[0]).toBeCloseTo(.61,2);expect(wilson95(0,0)).toBeNull();
  expect(calibrateReport({...report,rows:report.rows.map(r=>({...r,outcome:"fail",reward:0}))},[task])[0]?.observed).toBe("hard");
  expect(calibrateReport({...report,rows:report.rows.map((r,i)=>i<3?r:{...r,outcome:"fail",reward:0})},[task])[0]?.observed).toBe("medium");
 });
 it("withholds labels on incomplete, fixture, unbound or errored reports",()=>{
  for(const r of [{...report,fixture:true},{...report,bound:false},{...report,rows:report.rows.slice(1)},{...report,rows:[attempt("x",1,"error"),...report.rows.slice(1)]},{...report,modelIds:["x"],rows:report.rows.slice(0,3)}])expect(calibrateReport(r,[task])[0]?.observed).toBe("unrated");
  expect(calibrateReport(report,[{...task,id:"missing"}])[0]?.rate).toBeNull();
 });
});


it("distinguishes high overlap with changed numeric or negative constraints",()=>{
 const left={...task,requirements:["Preserve terminal output and allow a maximum of 20 characters"]};
 const right={...task,id:"b",requirements:["Preserve terminal output and allow a maximum of 30 characters"]};
 expect(diversitySignals([left,right])[0]).toMatchObject({flag:false,kind:"constraint difference"});
 expect(diversitySignals([{...task,requirements:["Allow the parser to process input and preserve the output exactly"]},{...task,id:"b",requirements:["Do not allow the parser to process input and preserve the output exactly"]}])[0]).toMatchObject({flag:false,kind:"constraint difference"});
});
it("preserves unknown telemetry and explicit rejection categories",()=>{
 expect(rejectionDetails([{status:"accepted"},{status:"rejected",phase:"tests",family:"Business rules",category:"candidate_rejected",reason:"Bad mapping",tokens_reported:12,duration_ms:20},{status:"rejected"}])).toEqual([
  {id:1,phase:"tests",family:"Business rules",category:"candidate_rejected",reason:"Bad mapping",tokens:12,duration:20},
  {id:2,phase:"unclassified",family:"Unknown family",category:"unclassified",reason:"No reason recorded",tokens:null,duration:null}
 ]);
});
it("withholds duplicate and aliased attempts, reports model disagreement",()=>{
 const dup=[report.rows[0]!,report.rows[0]!,...report.rows.slice(2)];
 expect(calibrateReport({...report,rows:dup},[task])[0]?.observed).toBe("unrated");
 const alias=report.rows.map(r=>({...r,providerModel:"same"}));
 expect(calibrateReport({...report,rows:alias},[task])[0]?.observed).toBe("unrated");
 const split=report.rows.map(r=>r.model==="x"?r:{...r,outcome:"fail" as const,reward:0});
 expect(calibrateReport({...report,rows:split},[task])[0]).toMatchObject({observed:"medium",modelSpread:1});
});
