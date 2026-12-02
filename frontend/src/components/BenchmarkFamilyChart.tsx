import type {Evidence,Result} from "../features/evidence/model";
import {benchmarkSummary} from "../features/evidence/model";
type Summary=ReturnType<typeof benchmarkSummary>;
type Cell={total:number;passed:number};
const tones=["#43875e","#c19140","#be735e","#798e50","#9d6844","#567c61"];
export function BenchmarkFamilyChart({evidence,attempts,summary}:{evidence:Evidence|null;attempts:Result[];summary:Summary}){
 const familyByTask=new Map(evidence?.tasks.map(t=>[t.id,t.family])??[]);
 const allFamilies=[...new Set(familyByTask.values())];
 const families=allFamilies.slice(0,12),shown=summary.slice(0,12);
 const modelTones=new Map([...summary].sort((a,b)=>a.model.localeCompare(b.model)).map((m,i)=>[m.model,tones[i%tones.length]]));
 const cells=new Map<string,Map<string,Cell>>();
 for(const attempt of attempts){
  const family=familyByTask.get(attempt.taskId);
  if(family===undefined)continue;
  let perFamily=cells.get(family);
  if(!perFamily){perFamily=new Map();cells.set(family,perFamily);}
  const cell=perFamily.get(attempt.model)??{total:0,passed:0};
  cell.total+=1;cell.passed+=Number(attempt.outcome==="pass");perFamily.set(attempt.model,cell);
 }
 return <div className="benchmark-visual"><section className="benchmark-family-chart"><h3>Model performance by task family</h3><p className="muted">Recorded pass rates, including failed attempts and errors. A dash means no attempts.</p>{families.length&&shown.length?<><div className="family-chart-scroll" role="region" aria-label="Model comparison chart" tabIndex={0}><div className="family-chart-frame" style={{minWidth:Math.max(260,families.length*Math.max(88,shown.length*32)+36)}}><div className="family-axis" aria-hidden="true">{[100,75,50,25,0].map(n=><span key={n}>{n}%</span>)}</div><div className="family-chart">{families.map(family=><div className="family-group" key={family}><div className="family-columns">{shown.map(m=>{const c=cells.get(family)?.get(m.model);const rate=c&&c.total?100*c.passed/c.total:null;return <div key={m.model} className="family-column" role="img" aria-label={m.model+" · "+family+": "+(c?c.passed+"/"+c.total+" passed":"no attempts")}><span className="family-value" style={{bottom:rate===null?"4px":"calc("+rate+"% + 4px)"}}>{rate===null?"—":Math.round(rate)+"%"}</span>{rate!==null&&<span className="family-bar" style={{height:rate+"%",background:modelTones.get(m.model)}}/>}</div>})}</div><strong>{family}</strong></div>)}</div></div></div><div className="model-legend">{shown.map(m=><span key={m.model}><i style={{background:modelTones.get(m.model)}}/>{m.model}</span>)}</div>{(allFamilies.length>families.length||summary.length>shown.length)&&<p className="muted">Chart shows up to 12 families and 12 models. Complete records remain in the tables below.</p>}</>:<p className="muted">No matching family observations in this comparison.</p>}</section><aside className="benchmark-overall"><h3>Overall results</h3>{shown.map(m=><div className="overall-row" key={m.model}><i style={{background:modelTones.get(m.model)}}/><span>{m.model}<small>{m.passed}/{m.total} passed</small></span><strong>{(100*m.passed/m.total).toFixed(1)}%</strong></div>)}{!shown.length&&<p className="muted">No comparable attempts.</p>}</aside></div>;
}
