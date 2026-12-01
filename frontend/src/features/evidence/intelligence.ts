import {gateIssues,type Task} from "./model";
import type {BenchmarkReport} from "./benchmark";
import {record} from "../pipeline/competition";

const aliases:Record<string,string>={permit:"allow",permits:"allow",allows:"allow",rejects:"reject",disallow:"reject",disallows:"reject",accepts:"accept",preserves:"preserve",retains:"preserve",retain:"preserve"};
const filler=new Set(["a","an","the","must","should","shall","to","please"]);
function canonical(values:string[]){
 return [...new Set(values.map(value=>(value.toLowerCase().match(/[a-z0-9]+/g)??[]).filter(w=>!filler.has(w)).map(w=>Object.hasOwn(aliases,w)?aliases[w]!:w).sort().join(" ")))].sort().join("\n");
}
function words(values:string[]){return new Set(values.join(" ").toLowerCase().match(/[a-z][a-z0-9_]+/g)??[]);}
export const similarityTaskLimit=50;
export function diversitySignals(tasks:Task[]){
 tasks=tasks.slice(0,similarityTaskLimit);
 const prepared=tasks.map(t=>({id:t.id,words:words(t.requirements),canonical:canonical(t.requirements)}));
 const pairs:{left:string;right:string;overlap:number;flag:boolean}[]=[];
 for(let i=0;i<prepared.length;i++)for(const b of prepared.slice(i+1)){
  const a=prepared[i]!;const x=a.words,y=b.words,union=new Set([...x,...y]);
  const overlap=union.size?[...x].filter(w=>y.has(w)).length/union.size:1;
  pairs.push({left:a.id,right:b.id,overlap,flag:overlap>=.8||a.canonical===b.canonical});
 }
 return pairs.sort((a,b)=>Number(b.flag)-Number(a.flag)||b.overlap-a.overlap||a.left.localeCompare(b.left)||a.right.localeCompare(b.right));
}
const guidance:Record<string,string>={
 baseline_feature:"Confirm every new feature test fails on the pinned baseline.",
 reference_feature:"Repair the reference implementation against failed requirements.",
 regression:"Preserve the existing passing test inventory before retrying.",
 repeatability:"Repeat the Oracle run under the same environment.",
 "missing patches":"Retrieve the missing reference and independent test patches.",
 "repeatability evidence":"Collect at least three consistent Oracle trials.",
 "mutation threshold":"Add discriminating tests for surviving implementation variants."
};
export function recommendations(tasks:Task[]){
 return tasks.flatMap(t=>{
  const issues=gateIssues(t);
  return issues.length?issues.map(issue=>({taskId:t.id,issue,action:guidance[issue]??"Inspect the underlying evidence."})):
   t.status!=="accepted"?[{taskId:t.id,issue:"reported status",action:"Inspect the rejection or pending execution before export."}]:[];
 });
}
export function attemptDiagnostics(attempts:unknown[]){
 const phases=new Map<string,{accepted:number;rejected:number;unknown:number}>();
 for(const entry of attempts){
  const phase=record(entry)&&typeof entry.phase==="string"&&["requirements","novelty","validation","accepted"].includes(entry.phase)?entry.phase:"unclassified";
  const row=phases.get(phase)??{accepted:0,rejected:0,unknown:0};
  if(record(entry)&&entry.status==="accepted")row.accepted++;
  else if(record(entry)&&entry.status==="rejected")row.rejected++;
  else row.unknown++;
  phases.set(phase,row);
 }
 return [...phases].map(([phase,counts])=>({phase,...counts}));
}
export function wilson95(passed:number,total:number):[number,number]|null{
 if(!total)return null;
 const p=passed/total,z=1.959963984540054,d=1+z*z/total,c=(p+z*z/(2*total))/d,w=z*Math.sqrt((p*(1-p)+z*z/(4*total))/total)/d;
 return [Math.max(0,c-w),Math.min(1,c+w)];
}
export function calibrateReport(report:BenchmarkReport,tasks:Task[]){
 const expected=report.modelIds.length*report.repetitions;
 return tasks.map(task=>{
  const rows=report.rows.filter(r=>r.taskId===task.id),valid=rows.filter(r=>r.outcome!=="error"),passed=valid.filter(r=>r.outcome==="pass").length;
  const complete=report.taskIds.includes(task.id)&&rows.length===expected&&report.modelIds.every(m=>rows.filter(r=>r.model===m).length===report.repetitions);
  const rate=valid.length?passed/valid.length:null;
  const reason=!report.bound?"Unbound report":report.fixture?"Fixture only":!complete?"Incomplete attempt matrix":valid.length!==rows.length?"Infrastructure or provider errors":valid.length<6||report.modelIds.length<2?"Need six valid attempts and two models":null;
  const observed=reason||rate===null?"unrated":rate>=.8?"easy":rate<.3?"hard":"medium";
  return {taskId:task.id,declared:task.difficulty,observed,reason,valid:valid.length,expected,rate,interval:wilson95(passed,valid.length)};
 });
}
