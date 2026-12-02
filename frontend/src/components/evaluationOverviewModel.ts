import type {Evidence,Result} from "../features/evidence/model";
/** O(n) aggregation; bounded chart samples preserve exact cumulative counts. */
export function evaluationOverview(evidence:Evidence|null,attempts:Result[]){
 const familyByTask=new Map(evidence?.tasks.map(t=>[t.id,t.family])??[]);
 const models=new Set<string>(),tasks=new Set<string>();const families=new Map<string,number>();
 const total=attempts.length,step=Math.max(1,Math.ceil((total-1)/49));
 const series:{index:number;rate:number}[]=[];let passed=0;
 for(const [i,a] of attempts.entries()){
  if(a.outcome==="pass")passed++;
  models.add(a.model);
  if(!tasks.has(a.taskId)){tasks.add(a.taskId);const family=familyByTask.get(a.taskId)??"Unmapped task";families.set(family,(families.get(family)??0)+1);}
  if(i%step===0||i===total-1)series.push({index:i+1,rate:passed/(i+1)});
 }
 return {total,passed,models:models.size,tasks:tasks.size,families:[...families.entries()].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])),series};
}
