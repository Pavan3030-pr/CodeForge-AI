import {useEffect,useState} from "react";
import {Plus,LayoutGrid,GitBranch,Workflow,FlaskConical,Boxes,Package,Menu,X,FileSearch,ChartBar,FileCheck2,Settings as SettingsIcon} from "lucide-react";
import {CommandPalette} from "../components/CommandPalette";
import {Brand} from "../components/Brand";
import {Landing} from "../pages/Landing";
import {Repositories} from "../pages/Repositories";
import {Workspace} from "../pages/Workspace";
import {Factory} from "../pages/Factory";
import {Validation} from "../pages/Validation";
import {Inspector} from "../pages/Inspector";
import {Benchmarks} from "../pages/Benchmarks";
import {Analytics} from "../pages/Analytics";
import {Exports} from "../pages/Exports";
import {Settings} from "../pages/Settings";
import {readRoute,href,type Route} from "./routes";
import {loadDrafts,saveDrafts,type Draft} from "../features/repositories/model";
import type {Evidence} from "../features/evidence/model";
const groups=[{name:"WORKSPACE",items:[{route:"workspace",title:"Overview",icon:LayoutGrid},{route:"repositories",title:"Repositories",icon:GitBranch},{route:"factory",title:"Task factory",icon:Workflow},{route:"validation",title:"Validation lab",icon:FlaskConical},{route:"inspector",title:"Task inspector",icon:FileSearch}]},{name:"INTELLIGENCE",items:[{route:"benchmarks",title:"Benchmarks",icon:Boxes},{route:"diversity",title:"Diversity",icon:ChartBar},{route:"reports",title:"Quality reports",icon:FileCheck2}]},{name:"DELIVERY",items:[{route:"exports",title:"Submission",icon:Package},{route:"settings",title:"Settings",icon:SettingsIcon}]}] as const;
export function App(){
 const [route,setRoute]=useState<Route>(()=>readRoute(location.hash));const [drafts,setDrafts]=useState(()=>{try{return loadDrafts(localStorage)}catch{return []}});const [menu,setMenu]=useState(false);const [error,setError]=useState("");const [evidence,setEvidence]=useState<Evidence|null>(null);const [source,setSource]=useState("");const [selected,setSelected]=useState("");
 useEffect(()=>{const update=()=>{setRoute(readRoute(location.hash));setMenu(false);window.scrollTo(0,0)};window.addEventListener("hashchange",update);return()=>window.removeEventListener("hashchange",update)},[]);
 useEffect(()=>{if(!menu)return;const close=(e:KeyboardEvent)=>{if(e.key==="Escape")setMenu(false)};window.addEventListener("keydown",close);return()=>window.removeEventListener("keydown",close)},[menu]);
 function change(d:Draft[]){setDrafts(d);try{saveDrafts(localStorage,d);setError("")}catch{setError("Browser storage unavailable. Changes will be lost on refresh.")}}
 function receive(e:Evidence,s:"file"|"api"){setEvidence(e);setSource(s==="file"?"Imported JSON · unverified provenance":"API response · reported evidence");setSelected(e.tasks[0]?.id??"");}
 function inspect(id:string){setSelected(id);location.hash=href("inspector");}
 if(route==="home")return <Landing/>;
 const title=groups.flatMap(g=>[...g.items]).find(n=>n.route===route)?.title;
 let page;
 switch(route){case "workspace":page=<Workspace drafts={drafts} evidence={evidence}/>;break;case "repositories":page=<Repositories drafts={drafts} onChange={change}/>;break;case "factory":page=<Factory onEvidence={receive}/>;break;case "validation":page=<Validation evidence={evidence} onEvidence={receive} onInspect={inspect} serverEvidence={source.startsWith("API response")}/>;break;case "inspector":page=<Inspector evidence={evidence} selected={selected} onSelect={setSelected} serverEvidence={source.startsWith("API response")}/>;break;case "benchmarks":page=<Benchmarks key={evidence?.runId??"empty"} evidence={evidence}/>;break;case "diversity":case "reports":page=<Analytics evidence={evidence} kind={route}/>;break;case "exports":page=<Exports evidence={evidence} source={source}/>;break;case "settings":page=<Settings onClear={()=>{setEvidence(null);setSource("");setSelected("");}}/>;break;}
 return <div className="shell project-shell"><a className="skip-link" href="#main-content" onClick={e=>{e.preventDefault();document.getElementById("main-content")?.focus()}}>Skip to content</a><aside className={"sidebar"+(menu?" open":"")} id="project-navigation"><nav aria-label="Workspace navigation">{groups.map(g=><div key={g.name}><p className="eyebrow nav-caption">{g.name}</p>{g.items.map(n=><a href={href(n.route)} key={n.route} aria-current={route===n.route?"page":undefined}><n.icon size={18}/>{n.title}</a>)}</div>)}</nav></aside>{menu&&<button className="mobile-overlay" aria-label="Close navigation" onClick={()=>setMenu(false)}/>}<div className="body"><header className="topbar"><a className="top-brand" href="#/" aria-label="CodeForge home"><Brand/></a><button className="icon-button mobile-menu" aria-label={menu?"Close menu":"Open menu"} aria-expanded={menu} aria-controls="project-navigation" onClick={()=>setMenu(!menu)}>{menu?<X/>:<Menu/>}</button><span className="project-crumb">Projects <span>/</span> Coding task factory <span>/</span> {title}</span><div className="topbar-actions"><CommandPalette commands={groups.flatMap(g=>[...g.items]).map(n=>({route:n.route,title:n.title,description:"Open "+n.title.toLowerCase()+" workflow"}))} onNavigate={r=>{setMenu(false);location.hash=href(r)}}/><span className="local">{evidence?"Evidence loaded":"Local workspace"}</span><a className="button primary compact top-new" href="#/factory"><Plus size={15}/> New run</a></div></header><main className="content" id="main-content" tabIndex={-1}>{error&&<p className="error" role="alert">{error}</p>}{evidence&&<div className="source-bar"><span>{source}</span><span>Run {evidence.runId}</span></div>}{page}</main><footer className="workspace-footer">CodeForge · Challenge 01 · Coding evaluation workbench</footer></div></div>;
}