import {useRef,useState} from "react";
import type {Evidence} from "../features/evidence/model";
import {parsePolicyComparison} from "../features/evidence/policy";
import {downloadJson} from "../features/pipeline/model";

export function PolicyComparison({evidence}:{evidence:Evidence}){
 const [report,setReport]=useState<ReturnType<typeof parsePolicyComparison>|null>(null),[error,setError]=useState("");
 const version=useRef(0);
 async function load(file:File|undefined){
  if(!file)return;
  const id=++version.current;
  setReport(null);setError("");
  try{
   if(file.size>32*1024*1024)throw new Error("Policy report must be smaller than 32 MiB.");
   const parsed=parsePolicyComparison(JSON.parse(await file.text()),evidence);
   if(id===version.current)setReport(parsed);
  }catch(e){if(id===version.current)setError(e instanceof Error?e.message:"Invalid policy report.");}
 }
 return <section className="panel stacked"><div className="panel-header"><div><h2>Generation strategy comparison</h2><p className="muted">Compare single-attempt generation against bounded repair using equal token and time caps on the same task specifications.</p></div><label className="button secondary file-button">Import policy report<input aria-label="Import policy report" type="file" accept=".json,application/json" onChange={e=>{void load(e.target.files?.[0]);e.target.value="";}}/></label></div>{error&&<p role="alert" className="error">{error}</p>}{report?<><p className="inline-notice">{report.fixtureSource?"Fixture source · not competition evidence":"Imported evidence · manifest matched, origin not authenticated"} · {report.model} · {report.rows.length}/{report.expected} attempts</p><p className="muted">{report.tokenCap.toLocaleString()} tokens and {report.timeCap} seconds per candidate. One pair per previously accepted spec; no generalizable ranking.</p><div className="table-wrap" role="region" aria-label="Policy outcomes" tabIndex={0}><table><thead><tr><th>Policy</th><th>Accepted</th><th>Rejected</th><th>Errors</th><th>Reported tokens</th><th>Time</th></tr></thead><tbody>{report.summary.map(p=><tr key={p.policy}><td>{p.policy==="single_attempt"?"Single attempt":"Bounded repair"}</td><td>{p.accepted}/{p.attempts}</td><td>{p.rejected}</td><td>{p.errors}</td><td>{p.tokens.toLocaleString()}</td><td>{(p.durationMs/1000).toFixed(1)} s</td></tr>)}</tbody></table></div><div className="table-wrap" role="region" aria-label="Paired strategy outcomes" tabIndex={0}><table><thead><tr><th>Task</th><th>Single attempt</th><th>Bounded repair</th><th>Comparison</th></tr></thead><tbody>{report.pairs.map(p=><tr key={p.taskId}><td>{p.taskId}</td><td>{p.single}</td><td>{p.repair}</td><td>{p.comparison}</td></tr>)}</tbody></table></div><div className="action-row"><button className="button secondary" onClick={()=>downloadJson("codeforge-strategy-analysis.json",report)}>Download strategy analysis</button><button className="button secondary" onClick={()=>{++version.current;setReport(null);setError("");}}>Clear policy report</button></div></>:<p className="muted">Import policy-comparison.json from the matching backend experiment. No policy advantage is assumed without observed results.</p>}</section>;
}
