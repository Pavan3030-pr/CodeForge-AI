import type {SVGProps} from "react";
import {spriteUrl,classes} from "virtual:codeforge-icon-sprite";
type Props=SVGProps<SVGSVGElement>&{size?:number|string;absoluteStrokeWidth?:boolean};
function icon(name:string){
 return function StaticIcon({size=24,color="currentColor",strokeWidth=2,absoluteStrokeWidth,className="",...props}:Props){
  return <svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={absoluteStrokeWidth?Number(strokeWidth)*24/Number(size):strokeWidth} strokeLinecap="round" strokeLinejoin="round" className={classes[name]+(className?" "+className:"")} aria-hidden="true" {...props}><use href={spriteUrl+"#"+name}/></svg>;
 };
}
export const AlignLeft=icon("AlignLeft");
export const AlertCircle=icon("AlertCircle");
export const ArrowRight=icon("ArrowRight");
export const Boxes=icon("Boxes");
export const ChartBar=icon("ChartBar");
export const Check=icon("Check");
export const CheckCircle2=icon("CheckCircle2");
export const Circle=icon("Circle");
export const Columns2=icon("Columns2");
export const Download=icon("Download");
export const FileCheck2=icon("FileCheck2");
export const FileCode2=icon("FileCode2");
export const FileSearch=icon("FileSearch");
export const FlaskConical=icon("FlaskConical");
export const GitBranch=icon("GitBranch");
export const LayoutGrid=icon("LayoutGrid");
export const Loader2=icon("Loader2");
export const Menu=icon("Menu");
export const MinusCircle=icon("MinusCircle");
export const Package=icon("Package");
export const Play=icon("Play");
export const Plus=icon("Plus");
export const RefreshCw=icon("RefreshCw");
export const Search=icon("Search");
export const Settings=icon("Settings");
export const ShieldCheck=icon("ShieldCheck");
export const Trash2=icon("Trash2");
export const Upload=icon("Upload");
export const Workflow=icon("Workflow");
export const X=icon("X");
export const XCircle=icon("XCircle");
