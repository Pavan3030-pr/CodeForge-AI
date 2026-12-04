export type Check = {name:string; outcome:"pass"|"fail"|"error"|"not_run"; detail:string};
export type Task = {id:string;title:string;family:string;difficulty:"easy"|"medium"|"hard";requirements:string[];referencePatch:string;testPatch:string;checks:Check[];mutantsKilled:number;mutantsTotal:number;repeatsPassed:number;repeatsTotal:number;status:"accepted"|"rejected"|"pending"};
export type Result = {taskId:string;model:string;outcome:"pass"|"fail"|"error";durationMs:number;costUsd:number|null};
export type Evidence = {schemaVersion:1;runId:string;repository:string;commit:string;tasks:Task[];benchmarks:Result[];provenance?:Record<string,unknown>};
export const requiredChecks = ["baseline_feature","reference_feature","regression","repeatability"] as const;
const obj=(v:unknown):v is Record<string,unknown>=>typeof v==="object"&&v!==null&&!Array.isArray(v);
const str=(v:unknown):v is string=>typeof v==="string"&&v.trim().length>0;
const text=(v:unknown):v is string=>typeof v==="string";
const int=(v:unknown):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=0;
const num=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>=0;
const one=(v:unknown,values:readonly string[])=>typeof v==="string"&&values.includes(v);
function check(v:unknown):v is Check{return obj(v)&&str(v.name)&&one(v.outcome,["pass","fail","error","not_run"])&&text(v.detail);}
function task(v:unknown):v is Task{
 if(!obj(v)||!str(v.id)||!str(v.title)||!str(v.family)||!one(v.difficulty,["easy","medium","hard"])||!Array.isArray(v.requirements)||!v.requirements.length||!v.requirements.every(str)||!text(v.referencePatch)||!text(v.testPatch)||!Array.isArray(v.checks)||!v.checks.every(check)||!one(v.status,["accepted","rejected","pending"]))return false;
 return int(v.mutantsKilled)&&int(v.mutantsTotal)&&v.mutantsKilled<=v.mutantsTotal&&int(v.repeatsPassed)&&int(v.repeatsTotal)&&v.repeatsPassed<=v.repeatsTotal;
}
function result(v:unknown):v is Result{return obj(v)&&str(v.taskId)&&str(v.model)&&one(v.outcome,["pass","fail","error"])&&num(v.durationMs)&&(v.costUsd===null||num(v.costUsd));}
export function parseEvidence(value:unknown):Evidence{
 if(!obj(value)||value.schemaVersion!==1||!str(value.runId)||!str(value.repository)||typeof value.commit!=="string"||!(/^[a-f0-9]{40}$/i.test(value.commit))||!Array.isArray(value.tasks)||!value.tasks.every(task)||!Array.isArray(value.benchmarks)||!value.benchmarks.every(result))throw new Error("Invalid CodeForge evidence schema (version 1).");
 const ids=new Set(value.tasks.map(t=>t.id));if(ids.size!==value.tasks.length||value.benchmarks.some(b=>!ids.has(b.taskId)))throw new Error("Task identifiers must be unique and benchmark results must reference existing tasks.");
 return {schemaVersion:1,runId:value.runId,repository:value.repository,commit:value.commit,tasks:value.tasks,benchmarks:value.benchmarks,...(obj(value.provenance)?{provenance:value.provenance}:{})};
}
export function gateIssues(t:Task):string[]{
 const issues:string[]=[];
 for(const name of requiredChecks){const matches=t.checks.filter(c=>c.name===name);if(matches.length!==1||matches[0]?.outcome!=="pass")issues.push(name);}
 if(!t.referencePatch.trim()||!t.testPatch.trim())issues.push("missing patches");
 if(t.repeatsTotal<3||t.repeatsPassed!==t.repeatsTotal)issues.push("repeatability evidence");
 if(t.mutantsTotal<3||t.mutantsKilled/t.mutantsTotal<.9)issues.push("mutation threshold");
 if(t.checks.some(c=>!requiredChecks.some(name=>name===c.name)&&c.outcome!=="pass"))issues.push("additional failed checks");
 if(new Set(t.checks.map(c=>c.name)).size!==t.checks.length&&!issues.includes("additional failed checks"))issues.push("duplicate checks");
 return issues;
}
export const eligible=(t:Task)=>t.status==="accepted"&&gateIssues(t).length===0;
export function families(tasks:Task[]){const counts=new Map<string,number>();for(const t of tasks)counts.set(t.family,(counts.get(t.family)??0)+1);return [...counts.entries()].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));}
export function benchmarkSummary(results:Result[]){const models=[...new Set(results.map(r=>r.model))];return models.map(model=>{const rows=results.filter(r=>r.model===model);return {model,total:rows.length,passed:rows.filter(r=>r.outcome==="pass").length,errors:rows.filter(r=>r.outcome==="error").length,meanMs:rows.reduce((sum,r)=>sum+r.durationMs,0)/rows.length,cost:rows.every(r=>r.costUsd!==null)?rows.reduce((sum,r)=>sum+(r.costUsd??0),0):null};});}
export function submission(e:Evidence):Evidence{const tasks=e.tasks.filter(eligible);const ids=new Set(tasks.map(t=>t.id));return {...e,tasks,benchmarks:e.benchmarks.filter(b=>ids.has(b.taskId))};}

// Dataset selection never changes the original evidence or certifies authenticity.
export function dataset(e:Evidence,family:string,difficulty:string){
 const {tasks:selected,benchmarks}=submission({...e,tasks:e.tasks.filter(t=>(family==="all"||t.family===family)&&(difficulty==="all"||t.difficulty===difficulty))});
 return {schemaVersion:1,kind:"private-evidence-dataset",sourceRunId:e.runId,repository:e.repository,commit:e.commit,
 selection:{family,difficulty,eligibleOnly:true,selected:selected.length,originalTasks:e.tasks.length},
 fixtureOnly:e.provenance?.fixtureOnly===true,provenanceVerified:false,submissionReady:false,
 tasks:selected,benchmarks};
}
export function recordedRepeats(t:Task){
 const rows=(t as Task&{repeatEvidence?:unknown}).repeatEvidence;
 if(!Array.isArray(rows)||rows.length>3)return [];
 return rows.filter((r):r is {attempt:number;feature:string;regression:string;passed:boolean}=>obj(r)&&int(r.attempt)&&r.attempt>=1&&r.attempt<=3&&text(r.feature)&&text(r.regression)&&typeof r.passed==="boolean");
}

// Imported mapping is a reported association, never an authenticated proof.
export function universalTrace(t:Task){
 const trace=(t as Task&{traceability?:unknown}).traceability;
 if(!obj(trace)||trace.status!=="mapped"||!Array.isArray(trace.requirements)||trace.requirements.length!==t.requirements.length)return [];
 const rows=trace.requirements;
 return rows.every((r,i)=>obj(r)&&r.requirement===i+1&&Array.isArray(r.tests)&&r.tests.length>0&&r.tests.length<=50&&r.tests.every(str)&&int(r.baselineFailures)&&r.baselineFailures<=r.tests.length&&typeof r.referencePassed==="boolean"&&int(r.mutationsDetected)&&r.mutationsDetected<=t.mutantsTotal)
 ? rows as {requirement:number;tests:string[];baselineFailures:number;referencePassed:boolean;mutationsDetected:number}[]:[];
}
