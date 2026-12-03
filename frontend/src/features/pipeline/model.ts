import type {Draft} from "../repositories/model";
export type RunConfig={repository:string;ref:string;count:number;families:string[];maxTokens:number;maxSeconds:number};
export const taskFamilies=["Business rules","State transitions","Data integrity","Authorization","Data processing","Cross-module interactions"] as const;
export function validateRun(c:RunConfig,drafts:Draft[]):string|null{
 if(!drafts.some(d=>d.url===c.repository&&d.ref===c.ref))return "Select a saved repository revision.";
 if(!Number.isInteger(c.count)||c.count<1||c.count>30)return "Task count must be 1–30.";
 if(!c.families.length||new Set(c.families).size!==c.families.length||c.families.some(f=>!(taskFamilies as readonly string[]).includes(f)))return "Select at least one supported task family.";
 if(!Number.isInteger(c.maxTokens)||c.maxTokens<1000||c.maxTokens>500000)return "Token budget must be 1,000–500,000.";
 if(!Number.isInteger(c.maxSeconds)||c.maxSeconds<60||c.maxSeconds>7200)return "Time budget must be 60–7,200 seconds.";
 return null;
}
export function downloadJson(name:string,data:unknown){const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)+"\n"],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}

export function universalPlan(c:RunConfig,drafts:Draft[],difficulty:string){const issue=validateRun(c,drafts);if(issue)throw Error(issue);if(!["easy","medium","hard","mixed"].includes(difficulty))throw Error("Invalid difficulty.");return {schemaVersion:1,mode:"universal" as const,execution:"planning-only" as const,config:c,difficulty};}
