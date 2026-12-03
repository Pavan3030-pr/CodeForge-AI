import {parseRunState,type RunState} from "../features/pipeline/runState";
import {parseEvidence,type Evidence} from "../features/evidence/model";
import {matchesCompetition,parseAudit,parsePassport,record,type Audit,type Passport} from "../features/pipeline/competition";
import type {RunConfig} from "../features/pipeline/model";
export type RunReceipt={runId:string};
export type Health={status:"ok";mode:"competition"|"development";providerConfigured:boolean;adapter:string};
// Only explicitly bounded, read-only evidence contention may be retried.
// Never replay generation, cancellation, retry or resume POST requests.
const evidenceRead=/^\/runs\/[^/]+\/(?:evidence|report|packages(?:\/[^/]+)?|tasks\/[^/]+\/passport)$/;
async function response(path:string,init?:RequestInit,accept="application/json"){
 const signal=AbortSignal.timeout(15000);
 const options:RequestInit={...init,credentials:"same-origin",cache:"no-store",redirect:"error",headers:{"Accept":accept,...(init?.body?{"Content-Type":"application/json"}:{})},signal};
 let res=await fetch("/api/v1"+path,options);
 for(let attempt=0;attempt<2&&res.status===429&&(!init?.method||init.method==="GET")&&evidenceRead.test(path);attempt++){
  const retryAfter=res.headers.get("Retry-After");
  if(retryAfter!=="2")break; // Backend evidence semaphore contract; do not retry other throttles.
  if(res.body)await res.body.cancel();
  await new Promise<void>(resolve=>setTimeout(resolve,2000));
  signal.throwIfAborted();
  res=await fetch("/api/v1"+path,options);
 }
 if(!res.ok){let detail="";if(res.headers.get("content-type")?.includes("application/json")){try{const data=await res.json();if(record(data)&&typeof data.detail==="string")detail=" "+data.detail.slice(0,300);}catch{/* Preserve HTTP status. */}}const hint=res.status===401?" Authenticate through the private gateway.":res.status===403?" Check the configured HTTPS origin and access permissions.":res.status===429?" The backend is busy; retry manually after the current operation.":res.status===503?" Check backend readiness before retrying.":"";throw new Error("Backend returned HTTP "+res.status+"."+detail+hint);}
 return res;
}
async function request(path:string,init?:RequestInit):Promise<unknown>{
 const res=await response(path,init);
 if(!res.headers.get("content-type")?.includes("application/json"))throw new Error("No CodeForge API response. Connect the backend first.");
 return res.json();
}
const runPath=(id:string)=>"/runs/"+encodeURIComponent(id);
const post={method:"POST",body:"{}"};
function receipt(data:unknown):RunReceipt{if(!record(data)||typeof data.runId!=="string"||!data.runId.trim())throw new Error("Invalid run receipt.");return {runId:data.runId};}
async function createRun(path:string,config:RunConfig):Promise<RunReceipt>{return receipt(await request(path,{method:"POST",body:JSON.stringify(config)}));}
export const startRun=(config:RunConfig)=>createRun("/runs",config);
export const startUniversal=(config:RunConfig&{adapter:string;difficulty:string;authorized:true;model?:string})=>createRun("/universal/runs",config);
export async function getEvidence(runId:string):Promise<Evidence>{const e=parseEvidence(await request(runPath(runId)+"/evidence"));if(e.runId!==runId)throw new Error("Evidence belongs to another run.");return e;}
export async function checkHealth():Promise<Health>{const data=await request("/health");if(!record(data)||data.status!=="ok"||!(data.mode==="competition"||data.mode==="development")||typeof data.providerConfigured!=="boolean"||typeof data.adapter!=="string")throw new Error("Backend health not confirmed.");return data as Health;}
export async function checkCompetition():Promise<void>{if(!matchesCompetition(await request("/competition/config")))throw new Error("Backend competition configuration does not match the pinned Click contract.");}
export async function getRunStatus(runId:string):Promise<RunState>{return parseRunState(await request(runPath(runId)),runId);}
export async function getRuns():Promise<RunState[]>{const v=await request("/runs");if(!record(v)||!Array.isArray(v.runs))throw new Error("Invalid run history.");return v.runs.map(x=>parseRunState(x,receipt(x).runId));}
export async function cancelRun(id:string){return parseRunState(await request(runPath(id)+"/cancel",post),id);}
export async function restartRun(id:string,kind:"retry"|"resume"){return receipt(await request(runPath(id)+"/"+kind,post));}
export async function getAudit(id:string):Promise<Audit>{return parseAudit(await request(runPath(id)+"/report"));}
export async function getPassport(id:string,task:string):Promise<Passport>{return parsePassport(await request(runPath(id)+"/tasks/"+encodeURIComponent(task)+"/passport"),task);}
export async function downloadPackage(id:string,task?:string){
 const res=await response(runPath(id)+"/packages"+(task?"/"+encodeURIComponent(task):""),undefined,"application/zip");
 if(!res.headers.get("content-type")?.includes("application/zip"))throw new Error("Expected a verified Harbor ZIP.");
 const blob=await res.blob();if(!blob.size||blob.size>32*1024*1024)throw new Error("Invalid package size.");
 const prefix=new Uint8Array(await blob.slice(0,4).arrayBuffer());if(prefix[0]!==80||prefix[1]!==75||prefix[2]!==3||prefix[3]!==4)throw new Error("Invalid ZIP signature.");
 const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=task?task+".zip":"codeforge-five-tasks.zip";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export async function checkReadiness(){
 const res=await fetch("/api/v1/readiness",{credentials:"same-origin",cache:"no-store",redirect:"error",headers:{Accept:"application/json"},signal:AbortSignal.timeout(15000)});
 if(res.status!==200&&res.status!==503)throw new Error("Readiness returned HTTP "+res.status+".");
 if(!res.headers.get("content-type")?.includes("application/json"))throw new Error("Invalid readiness response.");
 const data:unknown=await res.json();
 if(!record(data)||!record(data.checks)||data.providerConnectivity!=="not_checked"||!(data.status==="ready"||data.status==="not_ready"))throw new Error("Invalid readiness response.");
 const names=["database","artifactStorage","git","docker","providerConfiguration"];
 const checks=data.checks;
 if(names.some(n=>typeof checks[n]!=="boolean")||Object.entries(checks).some(([k,v])=>!([...names,"harbor"].includes(k))||typeof v!=="boolean")||(data.status==="ready")!==Object.values(checks).every(v=>v===true)||(res.status===200)!==(data.status==="ready"))throw new Error("Invalid readiness response.");
 return {ready:data.status==="ready",checks:Object.entries(checks).map(([name,value])=>({name,passed:value===true}))};
}
