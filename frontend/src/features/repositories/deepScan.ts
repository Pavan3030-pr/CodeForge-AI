import {compatibility} from "./compatibility";
import {readSource,type SourceSnapshot} from "../../services/repository";
import {checkHealth,checkCompetition} from "../../services/api";
import type {Draft} from "./model";

export type Finding={path:string;signals:string[]};
export type ScanReport={version:1;url:string;ref:string;commit:string;scannedAt:string;partial:boolean;files:number;modules:string[];candidateCount:number;findings:Finding[];unread:string[];adapter:string};
const manifests=/(?:^|\/)(?:package\.json|pyproject\.toml|pytest\.ini|setup\.cfg|requirements(?:[-.][^/]*)?\.txt|pom\.xml|build\.gradle(?:\.kts)?|CMakeLists\.txt)$/i;
const skip=/(?:^|\/)(?:node_modules|vendor|third_party|\.venv|venv|dist|build|target|\.git)(?:\/|$)/i;
export function candidates(snapshot:SourceSnapshot){
 return snapshot.files.filter(f=>f.type==="file"&&manifests.test(f.path)&&!skip.test(f.path)).sort((a,b)=>a.path.split("/").length-b.path.split("/").length||a.path.localeCompare(b.path));
}
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==="object"&&!Array.isArray(v);
/** Declared/configured signals only, never execute or evaluate source text. */
export function manifestSignals(path:string,content:string):string[]{
 const name=path.split("/").pop(),out=new Set<string>();
 if(name==="package.json"){
  const v:unknown=JSON.parse(content);if(!object(v))throw Error("Invalid package manifest.");
  const deps={...(object(v.dependencies)?v.dependencies:{}),...(object(v.devDependencies)?v.devDependencies:{}),...(object(v.peerDependencies)?v.peerDependencies:{})};
  for(const [key,label] of [["typescript","TypeScript"],["vitest","Vitest"],["jest","Jest"],["@jest/globals","Jest"],["mocha","Mocha"],["@playwright/test","Playwright"],["react","React"]])if(Object.hasOwn(deps,key!))out.add(label!);
  if(Array.isArray(v.workspaces)||object(v.workspaces))out.add("Node workspaces declared");
  out.add("Node package manifest");
 }else{
  // Strip line/XML comments before matching configuration declarations.
  const clean=content.replace(/<!--[\s\S]*?-->/g,"").replace(/^\s*(?:#|\/\/).*$/gm,"");
  if(name==="pom.xml"){
   if(!/<project(?:\s|>)/.test(clean))throw Error("Invalid Maven manifest.");
   out.add("Maven project");if(/<module>\s*[^<]+<\/module>/.test(clean))out.add("Maven modules declared");
   if(/<artifactId>\s*(?:junit|junit-jupiter(?:-api|-engine)?|junit-jupiter-params)\s*<\/artifactId>/.test(clean))out.add("JUnit declaration");
  }else if(name?.startsWith("build.gradle")){
   out.add("Gradle script");
   if(/\b(?:org\.junit|junit:junit|useJUnitPlatform\s*\()/.test(clean))out.add("JUnit configuration signal");
  }else if(name==="CMakeLists.txt"){
   if(/\b(?:project|cmake_minimum_required)\s*\(/i.test(clean))out.add("CMake project");
   if(/\b(?:enable_testing|add_test|include\s*\(\s*CTest)\s*(?:\(|\))/i.test(clean))out.add("CTest configuration signal");
   if(/\b(?:find_package\s*\(\s*GTest|gtest_discover_tests\s*\()/i.test(clean))out.add("GoogleTest configuration signal");
  }else{
   if(/^\s*\[(?:tool\.pytest\.ini_options|pytest)\]/m.test(clean)||/(?:^|["'\s,])pytest(?:[<>=!~\[\s"',;]|$)/m.test(clean))out.add("pytest declaration or configuration");
   if(/^\s*\[build-system\]/m.test(clean))out.add("Python build-system configuration");
   if(/^\s*\[tool\.poetry\]/m.test(clean))out.add("Poetry configuration");
  }
 }
 return [...out].sort();
}
export async function deepScan(draft:Draft,snapshot:SourceSnapshot):Promise<ScanReport>{
 const all=candidates(snapshot),selected=all.slice(0,8),findings:Finding[]=[],unread:string[]=[];
 for(const f of selected){try{if(f.size>100000)throw Error("oversized");const content=await readSource(draft.url,snapshot.commit,f.path);findings.push({path:f.path,signals:manifestSignals(f.path,content)});}catch{unread.push(f.path);}}
 const review=compatibility(draft.url,snapshot);
 let adapter="Universal execution not enabled";
 if(review.pinned){try{const health=await checkHealth();await checkCompetition();adapter=health.mode==="competition"&&health.adapter==="click-harbor-0.25.0"?"Click adapter reported by backend; execution not tested":"Backend profile mismatch";}catch{adapter="Backend availability not confirmed";}}
 return {version:1,url:draft.url,ref:draft.ref,commit:snapshot.commit,scannedAt:new Date().toISOString(),partial:!!snapshot.partial||all.length>selected.length||unread.length>0,files:review.inspectedFiles,modules:[...new Set(all.map(f=>f.path.includes("/")?f.path.slice(0,f.path.lastIndexOf("/")):"."))].slice(0,30),candidateCount:all.length,findings,unread,adapter};
}
const cacheKey=(d:Draft)=>"codeforge.scan.v1:"+d.url+"@"+d.ref;
const strings=(v:unknown,n:number):v is string[]=>Array.isArray(v)&&v.length<=n&&v.every(x=>typeof x==="string"&&x.length<=1024);
export function loadScan(d:Draft):ScanReport|null{
 try{const raw=localStorage.getItem(cacheKey(d));if(!raw||raw.length>65536)return null;const v:unknown=JSON.parse(raw);
 if(!object(v)||v.version!==1||v.url!==d.url||v.ref!==d.ref||typeof v.commit!=="string"||!/^[a-f0-9]{40}$/i.test(v.commit)||typeof v.scannedAt!=="string"||!Number.isFinite(Date.parse(v.scannedAt))||typeof v.partial!=="boolean"||!Number.isInteger(v.files)||!Number.isInteger(v.candidateCount)||!strings(v.modules,30)||!strings(v.unread,8)||typeof v.adapter!=="string"||v.adapter.length>200||!Array.isArray(v.findings)||v.findings.length>8||!v.findings.every(f=>object(f)&&typeof f.path==="string"&&f.path.length<=1024&&strings(f.signals,16)))return null;
 return v as ScanReport;}catch{return null;}
}
export function saveScan(d:Draft,r:ScanReport){try{localStorage.setItem(cacheKey(d),JSON.stringify(r));return true;}catch{return false;}}
