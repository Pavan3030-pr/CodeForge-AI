import {record,competition} from "../pipeline/competition";
import type {Evidence,Result} from "./model";
export type BenchmarkAttempt=Result&{providerModel:string;repetition:number;category:string;reward:number|null;tokens:number;fixture:boolean;budget:{tokens:number;seconds:number}};
export type BenchmarkReport={rows:BenchmarkAttempt[];expected:number;fixture:boolean;manifestHash:string;budget:{tokens:number;seconds:number};repetitions:number};
const integer=(v:unknown,min:number,max:number):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=min&&v<=max;
const number=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>=0;
export function parseBenchmark(v:unknown,evidence:Evidence):BenchmarkReport{
 if(!record(v)||evidence.repository!==competition.repository||v.base_commit!==evidence.commit||v.base_commit!==competition.ref||typeof v.fixture!=="boolean"||typeof v.source_manifest_sha256!=="string"||!/^[a-f0-9]{64}$/.test(v.source_manifest_sha256)||!Array.isArray(v.tasks)||!Array.isArray(v.models)||!record(v.model_identities)||!record(v.package_hashes)||!record(v.budget_per_attempt)||!integer(v.repetitions,1,5)||!Array.isArray(v.records))throw new Error("Invalid benchmark report or mismatched source commit.");
 const ids=new Set(evidence.tasks.map(t=>t.id));const tasks=v.tasks,models=v.models,budget=v.budget_per_attempt,identities=v.model_identities;
 if(tasks.length<1||tasks.length>5||tasks.some(t=>typeof t!=="string"||!ids.has(t))||new Set(tasks).size!==tasks.length||models.length<1||models.length>5||models.some(m=>typeof m!=="string"||!(/^[a-zA-Z0-9_-]{1,60}$/.test(m))||typeof identities[m]!=="string"||!String(identities[m]).trim())||new Set(models).size!==models.length||!integer(budget.tokens,1000,500000)||!integer(budget.seconds,60,7200))throw new Error("Invalid task inventory, model identity or benchmark budget.");
 const expected=tasks.length*models.length*v.repetitions;
 if(v.expected_attempts!==expected||v.records.length>expected||Object.keys(v.package_hashes).length!==tasks.length||tasks.some(t=>!record((v.package_hashes as Record<string,unknown>)[t])))throw new Error("Inconsistent benchmark inventory.");
 const seen=new Set<string>(),rows:BenchmarkAttempt[]=[];
 for(const x of v.records){
  if(!record(x)||typeof x.taskId!=="string"||!tasks.includes(x.taskId)||typeof x.model!=="string"||!models.includes(x.model)||typeof x.providerModel!=="string"||x.providerModel!==identities[x.model]||!integer(x.repetition,1,v.repetitions)||!(x.outcome==="pass"||x.outcome==="fail"||x.outcome==="error")||typeof x.category!=="string"||!number(x.durationMs)||!(x.costUsd===null||number(x.costUsd))||!(x.reward===null||number(x.reward)&&x.reward<=1)||!integer(x.tokens,0,Number.MAX_SAFE_INTEGER)||x.fixture!==v.fixture||!record(x.budget)||x.budget.tokens!==budget.tokens||x.budget.seconds!==budget.seconds)throw new Error("Invalid benchmark attempt.");
  const key=JSON.stringify([x.taskId,x.model,x.repetition]);if(seen.has(key))throw new Error("Duplicate benchmark attempt.");seen.add(key);
  rows.push({taskId:x.taskId,model:x.model,providerModel:x.providerModel,repetition:x.repetition,outcome:x.outcome,category:x.category,durationMs:x.durationMs,costUsd:x.costUsd,reward:x.reward,tokens:x.tokens,fixture:v.fixture,budget:{tokens:budget.tokens,seconds:budget.seconds}});
 }
 return {rows,expected,fixture:v.fixture,manifestHash:v.source_manifest_sha256,budget:{tokens:budget.tokens,seconds:budget.seconds},repetitions:v.repetitions};
}
