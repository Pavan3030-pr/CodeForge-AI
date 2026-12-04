import {describe,it,expect} from "vitest";
import {parseEvidence,eligible,gateIssues,families,benchmarkSummary,submission,dataset,recordedRepeats,universalTrace,type Task,type Evidence} from "./model";
const task:Task={id:"t1",title:"Feature",family:"Business rules",difficulty:"medium",requirements:["Reject expired coupon"],referencePatch:"+code",testPatch:"+test",checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass",detail:"fixture"})),mutantsKilled:9,mutantsTotal:10,repeatsPassed:3,repeatsTotal:3,status:"accepted"};
const fixture:Evidence={schemaVersion:1,runId:"r1",repository:"https://github.com/acme/shop",commit:"a".repeat(40),tasks:[task],benchmarks:[{taskId:"t1",model:"model-a",outcome:"pass",durationMs:1000,costUsd:null}]};
describe("evidence schema",()=>{it("accepts valid records",()=>expect(parseEvidence(fixture)).toEqual(fixture));it("rejects invalid versions",()=>expect(()=>parseEvidence({...fixture,schemaVersion:2})).toThrow());it("rejects malformed task records",()=>expect(()=>parseEvidence({...fixture,tasks:[{}]})).toThrow());it("rejects impossible counts",()=>expect(()=>parseEvidence({...fixture,tasks:[{...task,mutantsKilled:11}]})).toThrow());it("rejects duplicate tasks",()=>expect(()=>parseEvidence({...fixture,tasks:[task,task]})).toThrow());it("rejects orphan benchmark",()=>expect(()=>parseEvidence({...fixture,tasks:[]})).toThrow());});
describe("quality gate",()=>{it("accepts complete evidence",()=>expect(eligible(task)).toBe(true));it("blocks low mutation score",()=>expect(gateIssues({...task,mutantsKilled:8})).toContain("mutation threshold"));it("blocks missing checks",()=>expect(eligible({...task,checks:[]})).toBe(false));it("blocks insufficient repeats",()=>expect(eligible({...task,repeatsPassed:2,repeatsTotal:2})).toBe(false));it("blocks duplicates",()=>expect(eligible({...task,checks:[...task.checks,...task.checks]})).toBe(false));it("blocks rejected task",()=>expect(eligible({...task,status:"rejected"})).toBe(false));it("filters tasks and related results",()=>expect(submission({...fixture,tasks:[{...task,status:"rejected"}]})).toMatchObject({tasks:[],benchmarks:[]}));});
describe("metrics",()=>{it("counts families",()=>expect(families([task,{...task,id:"t2"}])).toEqual([["Business rules",2]]));it("does not invent unknown cost",()=>expect(benchmarkSummary(fixture.benchmarks)[0]?.cost).toBeNull());});
describe("dataset and evidence integrity",()=>{
 it("requires three variants and blocks additional failures",()=>{
  expect(eligible({...task,mutantsKilled:2,mutantsTotal:2})).toBe(false);
  expect(gateIssues({...task,checks:[...task.checks,{name:"test_consistency_review",outcome:"error",detail:"failed"}]})).toContain("additional failed checks");
 });
 it("rejects duplicate additional checks",()=>{const check={name:"mutation_detection",outcome:"pass" as const,detail:"fixture"};expect(gateIssues({...task,checks:[...task.checks,check,check]})).toContain("duplicate checks");});
 it("filters eligible tasks and bound benchmark rows without mutating source",()=>{
  const e={...fixture,tasks:[task,{...task,id:"t2",family:"Authorization"},{...task,id:"t3",status:"rejected" as const}]};
  const result=dataset(e,"Business rules","medium");
  expect(result).toMatchObject({selection:{selected:1,originalTasks:3},submissionReady:false,provenanceVerified:false,tasks:[task],benchmarks:fixture.benchmarks});
  expect(dataset(e,"Authorization","easy").tasks).toEqual([]);expect(e.tasks).toHaveLength(3);
 });
 it("only shows structured repeat records",()=>{
  const row={attempt:1,feature:"3 tests",regression:"1 test",passed:true};
  expect(recordedRepeats(task)).toEqual([]);
  expect(recordedRepeats({...task,repeatEvidence:[row,{attempt:4}]} as Task)).toEqual([row]);
 });
});

it("shows only bounded reported Universal requirement associations",()=>{
 const row={requirement:1,tests:["case-1"],baselineFailures:1,referencePassed:true,mutationsDetected:3};
 const mapped={...task,traceability:{status:"mapped",requirements:[row]}} as Task;
 expect(universalTrace(mapped)).toEqual([row]);
 expect(universalTrace(task)).toEqual([]);
 expect(universalTrace({...mapped,traceability:{status:"mapped",requirements:[{...row,baselineFailures:2}]}} as Task)).toEqual([]);
});
