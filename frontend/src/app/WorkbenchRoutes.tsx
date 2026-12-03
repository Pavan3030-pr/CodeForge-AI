import {Repositories} from "../pages/Repositories";
import {Factory} from "../pages/Factory";
import {Validation} from "../pages/Validation";
import {Inspector} from "../pages/Inspector";
import {Benchmarks} from "../pages/Benchmarks";
import {Analytics} from "../pages/Analytics";
import {Exports} from "../pages/Exports";
import {Settings} from "../pages/Settings";
import type {Route} from "./routes";
import type {Draft} from "../features/repositories/model";
import type {Evidence} from "../features/evidence/model";

type Props={route:Exclude<Route,"home"|"workspace">;drafts:Draft[];onChange:(drafts:Draft[])=>void;evidence:Evidence|null;source:string;selected:string;onSelect:(id:string)=>void;onEvidence:(evidence:Evidence,source:"file"|"api")=>void;onInspect:(id:string)=>void;onClear:()=>void};
/** Imported on first execution-workflow navigation, not on the landing page. */
export default function WorkbenchRoutes(p:Props){
 const serverEvidence=p.source.startsWith("API response");
 switch(p.route){
  case "repositories":return <Repositories drafts={p.drafts} onChange={p.onChange}/>;
  case "factory":return <Factory onEvidence={p.onEvidence} drafts={p.drafts}/>;
  case "validation":return <Validation evidence={p.evidence} onEvidence={p.onEvidence} onInspect={p.onInspect} serverEvidence={serverEvidence}/>;
  case "inspector":return <Inspector evidence={p.evidence} selected={p.selected} onSelect={p.onSelect} serverEvidence={serverEvidence}/>;
  case "benchmarks":return <Benchmarks key={(p.evidence?.runId??"empty")+":"+String(p.evidence?.provenance?.manifestSha256??"legacy")} evidence={p.evidence}/>;
  case "diversity":case "reports":return <Analytics evidence={p.evidence} kind={p.route} serverEvidence={serverEvidence}/>;
  case "exports":return <Exports evidence={p.evidence} source={p.source}/>;
  case "settings":return <Settings onClear={p.onClear} onClearDrafts={()=>p.onChange([])}/>;
 }
}
