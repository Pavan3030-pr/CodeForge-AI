import {defineConfig,type Plugin} from "vite";
import {createHash} from "node:crypto";
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import * as lucide from "lucide-react";

// Extract the exact locked Lucide geometry at build time. Artwork is a same-origin
// SVG asset, not executable JavaScript; no user content enters this sprite.
const names=["AlignLeft","AlertCircle","ArrowRight","Boxes","ChartBar","Check","CheckCircle2","Circle","Columns2","Download","FileCheck2","FileCode2","FileSearch","FlaskConical","GitBranch","LayoutGrid","Loader2","Menu","MinusCircle","Package","Play","Plus","RefreshCw","Search","Settings","ShieldCheck","Trash2","Upload","Workflow","X","XCircle"] as const;
function iconSprite():Plugin{
 const classes:Record<string,string>={};
 const symbols=names.map(name=>{
  const markup=renderToStaticMarkup(createElement(lucide[name]));
  const open=markup.match(/^<svg\b[^>]*>/)?.[0];
  const cls=open?.match(/\bclass="([^"]+)"/)?.[1];
  if(!open||!cls||!markup.endsWith("</svg>"))throw new Error("Unexpected locked icon markup: "+name);
  const content=markup.slice(open.length,-6);
  if(!/^(?:<(?:path|circle|ellipse|rect|line|polyline|polygon)\b[^>]*(?:\/>|><\/(?:path|circle|ellipse|rect|line|polyline|polygon)>))+$/.test(content)||/\b(?:on[a-z]+|href|style)\s*=/i.test(content))throw new Error("Unexpected icon geometry: "+name);
  classes[name]=cls;
  return '<symbol id="'+name+'" viewBox="0 0 24 24">'+content+'</symbol>';
 });
 const sprite='<svg xmlns="http://www.w3.org/2000/svg">'+symbols.join("")+'</svg>';
 const file="assets/codeforge-icons-"+createHash("sha256").update(sprite).digest("hex").slice(0,16)+".svg";
 const virtual="virtual:codeforge-icon-sprite",resolved="\0"+virtual;
 let emit=false;
 return {name:"codeforge-static-icons",
  configResolved(c){emit=c.command==="build"&&!c.build.ssr;},
  resolveId(id){if(id===virtual)return resolved;},
  load(id){if(id===resolved)return "export const spriteUrl="+JSON.stringify("/"+file)+";export const classes="+JSON.stringify(classes)+";";},
  buildStart(){if(emit)this.emitFile({type:"asset",fileName:file,source:sprite});},
  configureServer(server){server.middlewares.use((req,res,next)=>{if(req.url!=="/"+file){next();return;}res.setHeader("Content-Type","image/svg+xml");res.end(sprite);});}
 };
}
export default defineConfig({plugins:[iconSprite()],server:{proxy:{"/api/v1":{target:"http://127.0.0.1:8000",changeOrigin:false}}},preview:{proxy:{"/api/v1":{target:"http://127.0.0.1:8000",changeOrigin:false}}}});
