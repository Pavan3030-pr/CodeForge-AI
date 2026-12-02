import {readFile,writeFile,readdir,rm} from "node:fs/promises";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";

const directory=resolve(".prerender");
try{
 const entries=(await readdir(directory)).filter(name=>/^entry-landing\.(?:m?js)$/.test(name));
 if(entries.length!==1)throw new Error("Expected one landing SSR entry.");
 const {renderLanding,workbenchRoutes}=await import(pathToFileURL(resolve(directory,entries[0])).href);
 const output=renderLanding();
 const rootStart=output.indexOf('<div class="landing ');
 if(rootStart<0)throw new Error("Landing SSR markup missing.");
 // React can emit a leading resource hint. The existing HTML head already
 // preloads this same artwork; do not duplicate it inside the hydration root.
 const prefix=output.slice(0,rootStart);
 if(prefix&&(!/^(?:<link\b[^>]*>)+$/.test(prefix)||!prefix.includes("/editorial-bonsai.webp")))throw new Error("Unexpected SSR resource markup.");
 const landing=output.slice(rootStart);
 if(!landing.includes('id="landing-main"')||!landing.includes("/editorial-bonsai.webp"))throw new Error("Incomplete landing render.");
 const fonts=(await readdir("dist/assets")).filter(name=>/^manrope-latin-wght-normal-[\w-]+\.woff2$/.test(name));
 if(fonts.length!==1)throw new Error("Expected one compiled Latin Manrope font.");
 const html=await readFile("dist/index.html","utf8");
 if(!html.includes('<div id="root"></div>')||!html.includes("</head>"))throw new Error("Unexpected client HTML structure.");
 // Hash routes have no server-side request path. Hidden fragment markers
 // suppress the prerender on a direct workbench visit until React mounts.
 if(!Array.isArray(workbenchRoutes)||!workbenchRoutes.every(route=>/^[a-z]+$/.test(route)))throw new Error("Invalid workbench routes.");
 const markers=workbenchRoutes.flatMap(route=>[route,"/"+route]).map(route=>'<span hidden data-workbench-route id="'+route+'"></span>').join("");
 const style='<style>body:has([data-workbench-route]:target) #root>.landing{display:none}</style>';
 const font='<link rel="preload" as="font" type="font/woff2" crossorigin href="/assets/'+fonts[0]+'">';
 const result=html.replace("</head>",font+style+"</head>").replace('<div id="root"></div>',markers+'<div id="root" data-prerendered="landing">'+landing+'</div>');
 await writeFile("dist/index.html",result);
 console.log("LANDING_PRERENDER_VERIFIED",Buffer.byteLength(landing),"bytes; font preloaded; direct-route guard installed.");
}finally{
 await rm(directory,{recursive:true,force:true});
}
