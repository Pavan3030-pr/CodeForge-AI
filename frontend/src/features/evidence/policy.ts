import {competition,record} from "../pipeline/competition";
import type {Evidence} from "./model";

const policies=["single_attempt","bounded_repair"] as const;
type Policy=typeof policies[number];
type Outcome="accepted"|"rejected"|"error";
type Attempt={taskId:string;policy:Policy;outcome:Outcome;tokens:number;durationMs:number};
const integer=(v:unknown,min:number,max:number):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=min&&v<=max;
export function parsePolicyComparison(v:unknown,e:Evidence){
 if(!record(v)||v.method!=="paired fixed-cap repair policy comparison"||e.repository!==competition.repository||e.commit!==competition.ref||v.base_commit!==e.commit||typeof v.source_manifest_sha256!=="string"||!(/^[a-f0-9]{64}$/.test(v.source_manifest_sha256))||v.source_manifest_sha256!==e.provenance?.manifestSha256||typeof v.fixture_source!=="boolean"||v.fixture_source!==e.provenance?.fixtureOnly||typeof v.model!=="string"||!v.model.trim()||!integer(v.tokens_per_candidate,1000,500000)||!integer(v.seconds_per_candidate,60,7200)||!Array.isArray(v.tasks)||!Array.isArray(v.records))throw new Error("Invalid policy report or mismatched generation manifest.");
 const ids=new Set(e.tasks.map(t=>t.id)),tasks=v.tasks;
 if(!tasks.length||tasks.length>5||new Set(tasks).size!==tasks.length||tasks.some(t=>typeof t!=="string"||!ids.has(t))||v.expected_attempts!==2*tasks.length||v.records.length>2*tasks.length)throw new Error("Invalid policy experiment inventory.");
 const seen=new Set<string>(),rows:Attempt[]=[];
 for(const r of v.records){
  if(!record(r)||typeof r.taskId!=="string"||!tasks.includes(r.taskId)||!(r.policy==="single_attempt"||r.policy==="bounded_repair")||!(r.outcome==="accepted"||r.outcome==="rejected"||r.outcome==="error")||!integer(r.tokens,0,Number.MAX_SAFE_INTEGER)||!integer(r.durationMs,0,Number.MAX_SAFE_INTEGER))throw new Error("Invalid policy attempt.");
  const key=r.taskId+":"+r.policy;if(seen.has(key))throw new Error("Duplicate policy attempt.");seen.add(key);
  rows.push({taskId:r.taskId,policy:r.policy,outcome:r.outcome,tokens:r.tokens,durationMs:r.durationMs});
 }
 const summary=policies.map(policy=>{
  const selected=rows.filter(r=>r.policy===policy);
  return {policy,attempts:selected.length,accepted:selected.filter(r=>r.outcome==="accepted").length,rejected:selected.filter(r=>r.outcome==="rejected").length,errors:selected.filter(r=>r.outcome==="error").length,tokens:selected.reduce((s,r)=>s+r.tokens,0),durationMs:selected.reduce((s,r)=>s+r.durationMs,0)};
 });
 const pairs=(tasks as string[]).map(taskId=>{
  const single=rows.find(r=>r.taskId===taskId&&r.policy==="single_attempt")?.outcome??"missing";
  const repair=rows.find(r=>r.taskId===taskId&&r.policy==="bounded_repair")?.outcome??"missing";
  const comparison=single==="missing"||repair==="missing"?"incomplete":single==="error"||repair==="error"?"inconclusive":single===repair?"same":repair==="accepted"?"repair improved":"repair regressed";
  return {taskId,single,repair,comparison};
 });
 return {model:v.model,manifestHash:v.source_manifest_sha256,fixtureSource:v.fixture_source,tokenCap:v.tokens_per_candidate,timeCap:v.seconds_per_candidate,expected:2*tasks.length,rows,summary,pairs};
}
