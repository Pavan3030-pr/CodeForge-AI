import type {RunConfig} from "./model";
export const competition={repository:"https://github.com/pallets/click",ref:"cf19179e8e2fd54c601378cec9e0d21bb12b6fb1",count:5,families:["Business rules","State transitions","Data integrity","Data processing","Cross-module interactions"],harborVersion:"0.25.0"} as const;
export function competitionRun(maxTokens:number,maxSeconds:number):RunConfig{return {repository:competition.repository,ref:competition.ref,count:competition.count,families:[...competition.families],maxTokens,maxSeconds};}
export function validateBudget(c:RunConfig):string|null{
 if(!Number.isInteger(c.maxTokens)||c.maxTokens<1000||c.maxTokens>500000)return "Token budget must be 1,000–500,000.";
 if(!Number.isInteger(c.maxSeconds)||c.maxSeconds<60||c.maxSeconds>7200)return "Time budget must be 60–7,200 seconds.";
 return null;
}
export function record(v:unknown):v is Record<string,unknown>{return typeof v==="object"&&v!==null&&!Array.isArray(v);}
export function matchesCompetition(v:unknown):boolean{
 return record(v)&&v.mode==="competition"&&v.repository===competition.repository&&v.ref===competition.ref&&v.count===5&&v.harborVersion===competition.harborVersion&&Array.isArray(v.families)&&v.families.length===5&&competition.families.every(f=>(v.families as unknown[]).includes(f));
}
export type Audit={repository:string;commit:string;harborVersion:string;accepted:number;verified:number;required:5;fivePackageGate:boolean;distinctRequirementScreen:boolean;fixtureOnly?:boolean;submissionReady:false;remainingReview:string[];tasks:{taskId:string;family:string|null;verified:boolean;issues:string[]}[];attempts:unknown[];providerUsage:unknown[]};
const count=(v:unknown):v is number=>typeof v==="number"&&Number.isInteger(v)&&v>=0&&v<=5;
const strings=(v:unknown):v is string[]=>Array.isArray(v)&&v.every(x=>typeof x==="string");
export function parseAudit(v:unknown):Audit{
 if(!record(v)||v.repository!==competition.repository||v.commit!==competition.ref||v.harborVersion!==competition.harborVersion||v.required!==5||!count(v.accepted)||!count(v.verified)||v.verified>v.accepted||typeof v.fivePackageGate!=="boolean"||typeof v.distinctRequirementScreen!=="boolean"||v.submissionReady!==false||!strings(v.remainingReview)||!Array.isArray(v.tasks)||!Array.isArray(v.attempts)||!Array.isArray(v.providerUsage)||(v.fixtureOnly!==undefined&&typeof v.fixtureOnly!=="boolean"))throw new Error("Invalid competition verification report.");
 const tasks=v.tasks;if(tasks.length!==v.accepted||tasks.some(t=>!record(t)||typeof t.taskId!=="string"||!/^click-task-\d{3}$/.test(t.taskId)||!(typeof t.family==="string"||t.family===null)||typeof t.verified!=="boolean"||!strings(t.issues))||new Set(tasks.map(t=>t.taskId)).size!==tasks.length||tasks.filter(t=>t.verified).length!==v.verified)throw new Error("Inconsistent competition task inventory.");
 if(v.fivePackageGate&&(v.verified!==5||!v.distinctRequirementScreen||!competition.families.every(f=>tasks.some(t=>t.family===f&&t.verified))))throw new Error("Inconsistent five-package gate.");
 return v as Audit;
}
export type Passport={task:string;title:string;family:string;difficulty:string;packageVerified:true;commit:string;repository:string;harborVersion:string;requirements:string[];nop:{reward:number;feature?:unknown};oracle:{reward:number;feature?:unknown};oracle_repeats:unknown[];mutations:{killed:boolean;trial?:unknown}[];traceability:{requirement:number;tests:string[];nop_failed:boolean;oracle_passed:boolean}[];sha256:Record<string,string>};
export function parsePassport(v:unknown,id:string):Passport{
 if(!record(v)||v.task!==id||v.packageVerified!==true||v.commit!==competition.ref||v.repository!==competition.repository||v.harborVersion!==competition.harborVersion||typeof v.title!=="string"||typeof v.family!=="string"||typeof v.difficulty!=="string"||!strings(v.requirements)||!record(v.nop)||v.nop.reward!==0||!record(v.oracle)||v.oracle.reward!==1||!Array.isArray(v.oracle_repeats)||v.oracle_repeats.length!==2||!v.oracle_repeats.every(x=>record(x)&&x.reward===1)||!Array.isArray(v.mutations)||v.mutations.length!==3||!v.mutations.every(x=>record(x)&&x.killed===true)||!Array.isArray(v.traceability)||!v.traceability.length||!v.traceability.every(x=>record(x)&&typeof x.requirement==="number"&&strings(x.tests)&&x.nop_failed===true&&x.oracle_passed===true)||!record(v.sha256)||Object.keys(v.sha256).length!==12||!Object.values(v.sha256).every(x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x)))throw new Error("Invalid or inconsistent quality passport.");
 const passport=v as Passport;
 if(!passport.requirements.length||passport.requirements.some(r=>!r.trim())||passport.traceability.length!==passport.requirements.length||new Set(passport.traceability.map(r=>r.requirement)).size!==passport.requirements.length||passport.traceability.some(r=>!Number.isInteger(r.requirement)||r.requirement<1||r.requirement>passport.requirements.length||!r.tests.length||r.tests.some(t=>!t.trim())||new Set(r.tests).size!==r.tests.length))throw new Error("Incomplete or duplicate requirement traceability.");
 return passport;
}
