import {parseRunState,type RunState} from "../features/pipeline/runState";
import {parseEvidence,type Evidence} from "../features/evidence/model";
import type {RunConfig} from "../features/pipeline/model";
export type RunReceipt={runId:string};
async function request(path:string,init?:RequestInit):Promise<unknown>{
 const res=await fetch("/api/v1"+path,{...init,headers:{"Accept":"application/json",...(init?.body?{"Content-Type":"application/json"}:{})},signal:AbortSignal.timeout(15000)});
 if(!res.ok)throw new Error("Backend returned HTTP "+res.status+".");
 if(!res.headers.get("content-type")?.includes("application/json"))throw new Error("No CodeForge API response. Connect the backend first.");
 return res.json();
}
export async function startRun(config:RunConfig):Promise<RunReceipt>{const data=await request("/runs",{method:"POST",body:JSON.stringify(config)});if(typeof data!=="object"||data===null||!("runId" in data)||typeof data.runId!=="string"||!data.runId.trim())throw new Error("Invalid run receipt.");return {runId:data.runId};}
export async function getEvidence(runId:string):Promise<Evidence>{return parseEvidence(await request("/runs/"+encodeURIComponent(runId)+"/evidence"));}
export async function checkHealth():Promise<void>{const data=await request("/health");if(typeof data!=="object"||data===null||!("status" in data)||data.status!=="ok")throw new Error("Backend health not confirmed.");}

export async function getRunStatus(runId:string):Promise<RunState>{return parseRunState(await request("/runs/"+encodeURIComponent(runId)),runId);}
