import {Fragment} from "react";
import type {ReactNode} from "react";
import {eligible,type Task} from "../features/evidence/model";
import {FileSearch,Upload,ShieldCheck,AlertCircle} from "lucide-react";
export function Heading({kicker,title,description,action}:{kicker:string;title:string;description:string;action?:ReactNode}){return <header className="work-heading"><div className="page-heading"><p className="eyebrow">{kicker}</p><h1>{title}</h1><p>{description}</p></div>{action}</header>;}
export function Empty({title,description}:{title:string;description:string}){return <div className="empty evidence-empty"><FileSearch size={34} strokeWidth={1.4}/><h2>{title}</h2><p>{description}</p><a href="#/validation" className="button secondary"><Upload size={16}/> Import evidence</a></div>;}
export function Status({value}:{value:string}){return <span className={"status status-"+value}>{value.replaceAll("_"," ")}</span>;}
export function Meter({value,label}:{value:number;label:string}){const bounded=Math.max(0,Math.min(100,value));return <div className="meter"><div className="meter-label"><span>{label}</span><strong>{value.toFixed(1)}%</strong></div><div className="meter-track" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={bounded}><span style={{width:bounded+"%"}}/></div></div>;}

export function GateStatus({task}:{task:Task}){const ok=eligible(task);return <span className={"gate-status "+(ok?"gate-eligible":"gate-blocked")}>{ok?<ShieldCheck size={15}/>:<AlertCircle size={15}/>} {ok?"Eligible":"Blocked"}</span>;}

/** A consistent, evidence-only summary strip. Unknown values remain explicit. */
export function MetricStrip({label,items}:{label:string;items:readonly {label:string;value:ReactNode;note?:string}[]}){return <section aria-label={label} className={"metric-strip"+(items.length===4?" metric-strip-four":"")}>{items.map(item=><article key={item.label}><span>{item.label}</span><strong>{item.value}</strong>{item.note&&<small>{item.note}</small>}</article>)}</section>}

/** Share static semantic table headers without changing table layout. */
export function TableHead({columns}:{columns:readonly string[]}){return <thead><tr>{columns.map(label=><th key={label}>{label}</th>)}</tr></thead>}
export function Manifest({rows}:{rows:readonly (readonly [string,ReactNode])[]}){return <dl className="manifest">{rows.map(([label,value])=><Fragment key={label}><dt>{label}</dt><dd>{value}</dd></Fragment>)}</dl>}
