import {record,competition} from "../pipeline/competition";
import {eligible,type Evidence,type Result} from "./model";
export type BenchmarkAttempt=Result&{providerModel:string;repetition:number;category:string;reward:number|null;tokens:number;fixture:boolean;budget:{tokens:number;seconds:number}};
export type BenchmarkReport={rows:BenchmarkAttempt[];expected:number;fixture:boolean;manifestHash:string;budget:{tokens:number;seconds:number};repetitions:number;bound:boolean;taskIds:string[];modelIds:string[];universal?:boolean};
const integer=(v:unknown,min:number,max:number):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=min&&v<=max;
const number=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>=0;
const hash=(v:unknown):v is string=>typeof v==="string"&&/^[a-f0-9]{64}$/.test(v);
function hashMap(v:unknown):v is Record<string,string>{
 return record(v)&&Object.keys(v).length>0&&Object.entries(v).every(([name,digest])=>name.length>0&&hash(digest));
}
function sameHashes(a:Record<string,string>,b:Record<string,string>){
 return Object.keys(a).length===Object.keys(b).length&&Object.entries(a).every(([key,value])=>Object.hasOwn(b,key)&&b[key]===value);
}
export function parseBenchmark(v:unknown,evidence:Evidence):BenchmarkReport{
 if(!record(v))throw new Error("Invalid benchmark report.");
 const universal=v.kind==="universal-benchmark-v1",manifestHash=universal?v.source_evidence_sha256:v.source_manifest_sha256,packages=universal?v.task_bindings:v.package_hashes;
 if(v.base_commit!==evidence.commit||typeof v.fixture!=="boolean"||!hash(manifestHash)||!Array.isArray(v.tasks)||!Array.isArray(v.models)||!record(v.model_identities)||!record(packages)||!record(v.budget_per_attempt)||!integer(v.repetitions,1,universal?3:5)||!Array.isArray(v.records))throw new Error("Invalid benchmark report or mismatched source commit.");
 if(universal?(v.schemaVersion!==1||v.source_run_id!==evidence.runId||v.repository!==evidence.repository||v.adapter!==evidence.provenance?.adapter||!["python-unittest-v1","typescript-node-v1","cpp-ctest-v1","java-junit-v1"].includes(String(v.adapter))||evidence.provenance?.fixtureOnly===true&&!v.fixture):(evidence.repository!==competition.repository||v.base_commit!==competition.ref))throw new Error("Benchmark source identity mismatch.");
 const ids=new Set(evidence.tasks.map(t=>t.id));const tasks=v.tasks,models=v.models,budget=v.budget_per_attempt,identities=v.model_identities;
 if(tasks.length<1||tasks.length>5||tasks.some(t=>typeof t!=="string"||!ids.has(t))||new Set(tasks).size!==tasks.length||models.length<(universal?2:1)||models.length>5||models.some(m=>typeof m!=="string"||!(/^[a-zA-Z0-9_-]{1,60}$/.test(m))||typeof identities[m]!=="string"||!String(identities[m]).trim())||new Set(models).size!==models.length||!integer(budget.tokens,1000,500000)||!integer(budget.seconds,60,7200))throw new Error("Invalid task inventory, model identity or benchmark budget.");
 if(Object.keys(identities).length!==models.length||new Set(models.map(m=>String(identities[m]).trim().toLowerCase())).size!==models.length)throw new Error("Duplicate or extra benchmark model identities.");
 const expected=tasks.length*models.length*v.repetitions;
 if(v.expected_attempts!==expected||v.records.length>expected||Object.keys(packages).length!==tasks.length||tasks.some(t=>!hashMap(packages[t])))throw new Error("Inconsistent benchmark inventory.");
 const manifest=evidence.provenance?.manifestSha256, hashes=evidence.provenance?.packageHashes;
 const bound=universal||manifest!==undefined||hashes!==undefined;
 if(universal){
  const specs=v.task_specs;
  if(!record(specs)||Object.keys(specs).length!==tasks.length)throw new Error("Invalid benchmark task specifications.");
  for(const id of tasks){
   const task=evidence.tasks.find(t=>t.id===id)!;
   const p=(task as unknown as Record<string,unknown>).passport,claimed=packages[id];
   if(!eligible(task)||!record(p)||!hashMap(claimed)||!sameHashes(claimed,{referenceSha256:String(p.referenceSha256),testSha256:String(p.testSha256)})||JSON.stringify(specs[id])!==JSON.stringify([task.title,task.family,task.difficulty,task.requirements]))throw new Error("Benchmark task passport or specification mismatch.");
  }
 }else if(bound){
  if(!hash(manifest)||manifest!==v.source_manifest_sha256||!record(hashes)||evidence.provenance?.fixtureOnly!==v.fixture)throw new Error("Benchmark generation manifest or fixture provenance does not match loaded evidence.");
  const reported=packages;
  for(const id of tasks){
   const actual=hashes[id],claimed=reported[id];
   if(!hashMap(actual)||!hashMap(claimed)||!sameHashes(actual,claimed))throw new Error("Benchmark package hashes do not match loaded evidence.");
  }
 }
 const seen=new Set<string>(),rows:BenchmarkAttempt[]=[],prompts=new Map<string,string>();
 for(const x of v.records){
  if(!record(x)||typeof x.taskId!=="string"||!tasks.includes(x.taskId)||typeof x.model!=="string"||!models.includes(x.model)||typeof x.providerModel!=="string"||x.providerModel!==identities[x.model]||!integer(x.repetition,1,v.repetitions)||!(x.outcome==="pass"||x.outcome==="fail"||x.outcome==="error")||typeof x.category!=="string"||!number(x.durationMs)||!(x.costUsd===null||number(x.costUsd))||!(x.reward===null||number(x.reward)&&x.reward<=1)||!integer(x.tokens,0,Number.MAX_SAFE_INTEGER)||x.fixture!==v.fixture||!record(x.budget)||x.budget.tokens!==budget.tokens||x.budget.seconds!==budget.seconds)throw new Error("Invalid benchmark attempt.");
  if(universal){
   if(!hash(x.promptSha256)||prompts.has(x.taskId)&&prompts.get(x.taskId)!==x.promptSha256||x.outcome!=="error"&&(x.costUsd!==0||x.tokens>budget.tokens)||!v.fixture&&!String(x.providerModel).endsWith(":free"))throw new Error("Inconsistent Universal prompt, budget or cost.");
   prompts.set(x.taskId,x.promptSha256);
  }
  if((x.outcome==="pass"&&x.reward!==1)||(x.outcome==="error"&&x.reward!==null)||(x.outcome==="fail"&&x.reward===1)||(x.category==="invalid_solution"&&(x.outcome!=="fail"||x.reward!==null)))throw new Error("Benchmark reward and outcome are inconsistent.");
  const key=JSON.stringify([x.taskId,x.model,x.repetition]);if(seen.has(key))throw new Error("Duplicate benchmark attempt.");seen.add(key);
  rows.push({taskId:x.taskId,model:x.model,providerModel:x.providerModel,repetition:x.repetition,outcome:x.outcome,category:x.category,durationMs:x.durationMs,costUsd:x.costUsd,reward:x.reward,tokens:x.tokens,fixture:v.fixture,budget:{tokens:budget.tokens,seconds:budget.seconds}});
 }
 return {rows,expected,fixture:v.fixture,manifestHash,budget:{tokens:budget.tokens,seconds:budget.seconds},repetitions:v.repetitions,bound,taskIds:[...tasks] as string[],modelIds:[...models] as string[],...(universal?{universal:true}:{})};
}
