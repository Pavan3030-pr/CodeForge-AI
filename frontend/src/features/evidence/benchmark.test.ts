import {describe,it,expect} from "vitest";
import {parseBenchmark} from "./benchmark";
import {competition} from "../pipeline/competition";
import type {Evidence} from "./model";
const evidence:Evidence={schemaVersion:1,runId:"run",repository:competition.repository,commit:competition.ref,tasks:[{id:"click-task-001",title:"Fixture",family:"Business rules",difficulty:"easy",requirements:["Test"],referencePatch:"",testPatch:"",checks:[],mutantsKilled:0,mutantsTotal:3,repeatsPassed:0,repeatsTotal:3,status:"pending"}],benchmarks:[]};
const row={taskId:"click-task-001",model:"a",providerModel:"model-a",repetition:1,outcome:"fail",category:"invalid_solution",reward:null,tokens:100,durationMs:2,costUsd:null,fixture:true,budget:{tokens:1000,seconds:60}};
const report={base_commit:competition.ref,fixture:true,source_manifest_sha256:"a".repeat(64),tasks:[row.taskId],models:["a"],model_identities:{a:"model-a"},package_hashes:{"click-task-001":{"instruction.md":"b".repeat(64)}},budget_per_attempt:row.budget,repetitions:2,expected_attempts:2,records:[row]};
describe("CLI report import",()=>{
 it("preserves partial, fixture and missing reward status",()=>expect(parseBenchmark(report,evidence)).toMatchObject({rows:[row],expected:2,fixture:true,bound:false}));
 it("rejects unrelated commit and task",()=>{expect(()=>parseBenchmark({...report,base_commit:"b".repeat(40)},evidence)).toThrow();expect(()=>parseBenchmark({...report,tasks:["missing"]},evidence)).toThrow();});
 it("rejects duplicate and inconsistent attempts",()=>{expect(()=>parseBenchmark({...report,records:[row,row]},evidence)).toThrow();expect(()=>parseBenchmark({...report,records:[{...row,fixture:false}]},evidence)).toThrow();expect(()=>parseBenchmark({...report,records:[{...row,reward:2}]},evidence)).toThrow();});
});

describe("Benchmark generation binding",()=>{
 const boundEvidence:Evidence={...evidence,provenance:{manifestSha256:report.source_manifest_sha256,packageHashes:report.package_hashes,fixtureOnly:true}};
 it("matches exact manifest and verified package hashes",()=>expect(parseBenchmark(report,boundEvidence).bound).toBe(true));
 it("rejects different runs that reuse task identifiers",()=>expect(()=>parseBenchmark({...report,source_manifest_sha256:"c".repeat(64)},boundEvidence)).toThrow(/manifest/));
 it("rejects changed or missing package hashes",()=>{
  expect(()=>parseBenchmark({...report,package_hashes:{"click-task-001":{"instruction.md":"c".repeat(64)}}},boundEvidence)).toThrow(/package hashes/);
  expect(()=>parseBenchmark({...report,package_hashes:{"click-task-001":{}}},boundEvidence)).toThrow(/inventory/);
  expect(()=>parseBenchmark(report,{...boundEvidence,provenance:{...boundEvidence.provenance,packageHashes:{}}})).toThrow(/package hashes/);
 });
 it("rejects partial binding and fixture disagreement",()=>{
  expect(()=>parseBenchmark(report,{...evidence,provenance:{manifestSha256:report.source_manifest_sha256}})).toThrow(/manifest/);
  expect(()=>parseBenchmark(report,{...boundEvidence,provenance:{...boundEvidence.provenance,fixtureOnly:false}})).toThrow(/fixture/);
 });
 it("rejects inconsistent rewards and duplicate model identities",()=>{
  expect(()=>parseBenchmark({...report,records:[{...row,outcome:"pass"}]},boundEvidence)).toThrow(/reward/);
  expect(()=>parseBenchmark({...report,records:[{...row,reward:0}]},boundEvidence)).toThrow(/reward/);
  expect(()=>parseBenchmark({...report,models:["a","b"],model_identities:{a:"model-a",b:" MODEL-A "},expected_attempts:4},boundEvidence)).toThrow(/identities/);
 });
});

describe("Universal controlled benchmark import",()=>{
 const passport={referenceSha256:"b".repeat(64),testSha256:"c".repeat(64)};
 const t={...evidence.tasks[0]!,status:"accepted" as const,referencePatch:"+ref",testPatch:"+test",repeatsPassed:3,mutantsKilled:3,passport,
 checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass" as const,detail:"fixture"}))};
 const e:Evidence={...evidence,repository:"https://github.com/acme/shop",commit:"d".repeat(40),tasks:[t],provenance:{adapter:"python-unittest-v1"}};
 const a={...row,taskId:t.id,costUsd:0,promptSha256:"e".repeat(64)};
 const r={kind:"universal-benchmark-v1",schemaVersion:1,source_run_id:e.runId,repository:e.repository,base_commit:e.commit,adapter:"python-unittest-v1",fixture:true,source_evidence_sha256:"a".repeat(64),tasks:[t.id],models:["a","b"],model_identities:{a:"model-a",b:"model-b"},task_bindings:{[t.id]:passport},task_specs:{[t.id]:[t.title,t.family,t.difficulty,t.requirements]},budget_per_attempt:a.budget,repetitions:1,expected_attempts:2,records:[a,{...a,model:"b",providerModel:"model-b"}]};
 it("binds fixture comparisons without claiming live results",()=>expect(parseBenchmark(r,e)).toMatchObject({bound:true,universal:true,fixture:true,expected:2}));
 it("rejects changed source, task specification, or passport",()=>{
  expect(()=>parseBenchmark({...r,source_run_id:"different"},e)).toThrow(/identity/);
  expect(()=>parseBenchmark(r,{...e,tasks:[{...t,requirements:["Different requirement"]}]})).toThrow(/specification/);
  expect(()=>parseBenchmark({...r,task_bindings:{[t.id]:{...passport,testSha256:"f".repeat(64)}}},e)).toThrow(/passport/);
 });
 it("rejects inconsistent prompts and nonzero or unknown charges on valid trials",()=>{
  expect(()=>parseBenchmark({...r,records:[a,{...r.records[1],promptSha256:"f".repeat(64)}]},e)).toThrow(/prompt/);
  expect(()=>parseBenchmark({...r,records:[{...a,costUsd:null}]},e)).toThrow(/cost/);
  expect(()=>parseBenchmark({...r,records:[{...a,tokens:1001}]},e)).toThrow(/budget/);
 });
});
