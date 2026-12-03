export const stages=["repository","requirements","reference","tests","validation","export"] as const;
export type StageName=typeof stages[number];
export type StageState="pending"|"running"|"passed"|"failed"|"skipped";
export type RunState={runId:string;status:"queued"|"running"|"completed"|"failed"|"cancelled";stages:{name:StageName;status:StageState;detail:string}[];mode?:"competition"|"development";reason?:string;cancelRequested?:boolean;retryOf?:string|null;recoverableCandidates?:number;createdAt?:string;updatedAt?:string;events?:{at:string;stage:StageName;status:StageState;detail:string}[]};
const terminalStates=["completed","failed","cancelled"],runStates=["queued","running",...terminalStates],stageStates=["pending","running","passed","failed","skipped"];
export function parseRunState(v:unknown,expected:string):RunState{
 if(typeof v!=="object"||v===null)throw new Error("Invalid run status.");
 const o=v as Record<string,unknown>;
 if(o.runId!==expected||typeof o.status!=="string"||!runStates.includes(o.status)||!Array.isArray(o.stages))throw new Error("Invalid run status.");
 const seen=new Set<string>();
 for(const s of o.stages){if(typeof s!=="object"||s===null||!stages.includes(s.name)||!stageStates.includes(s.status)||typeof s.detail!=="string"||seen.has(s.name))throw new Error("Invalid run stage.");seen.add(s.name);}
 if(o.mode!==undefined&&o.mode!=="competition"&&o.mode!=="development"||o.reason!==undefined&&typeof o.reason!=="string"||o.cancelRequested!==undefined&&typeof o.cancelRequested!=="boolean"||o.retryOf!==undefined&&o.retryOf!==null&&typeof o.retryOf!=="string"||o.createdAt!==undefined&&typeof o.createdAt!=="string"||o.updatedAt!==undefined&&typeof o.updatedAt!=="string")throw new Error("Invalid run metadata.");
 if(o.recoverableCandidates!==undefined&&(typeof o.recoverableCandidates!=="number"||!Number.isInteger(o.recoverableCandidates)||o.recoverableCandidates<1||o.recoverableCandidates>30))throw new Error("Invalid checkpoint count.");
 if(o.events!==undefined&&(!Array.isArray(o.events)||o.events.some(e=>typeof e!=="object"||e===null||typeof e.at!=="string"||!stages.includes(e.stage)||!stageStates.includes(e.status)||typeof e.detail!=="string")))throw new Error("Invalid run event.");
 return o as RunState;
}
export const terminal=(status:RunState["status"])=>terminalStates.includes(status);
const key="codeforge.last-run.v1";
export function loadRun(universal=false):string{try{return sessionStorage.getItem(universal?key+".universal":key)??"";}catch{return "";}}
export function saveRun(id:string,universal=false){try{const k=universal?key+".universal":key;if(id)sessionStorage.setItem(k,id);else sessionStorage.removeItem(k);}catch{/* Run receipt remains in memory. */}}
