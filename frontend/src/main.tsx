import { StrictMode } from "react";
import { createRoot,hydrateRoot } from "react-dom/client";
import {readRoute} from "./app/routes";
import { App } from "./app/App";
import "@fontsource-variable/manrope";
import "./styles/global.css";
import "./styles/approved-design.css";
import "./styles/editorial-reference.css";
import "./styles/workbench-system.css";
const element = document.getElementById("root");
if (!element) throw new Error("Missing root");
const root:HTMLElement=element;
const initialRoute=readRoute(location.hash);
function application(initialWorkbench?:typeof import("./app/WorkbenchRoutes").default){
 return <StrictMode><App initialRoute={initialRoute} initialWorkbench={initialWorkbench}/></StrictMode>;
}
// Hydrate the prerendered landing only. Keep its network path independent
// of the heavy tools, while resolving cold workbench entries before React mounts.
if(initialRoute==="home"&&root.dataset.prerendered==="landing"){
 hydrateRoot(root,application());
}else{
 root.replaceChildren();
 if(initialRoute==="home"||initialRoute==="workspace"){
  createRoot(root).render(application());
 }else{
  const loading=document.createElement("p");
  loading.className="muted";
  loading.setAttribute("role","status");
  loading.textContent="Loading workspace…";
  root.append(loading);
  const mount=(initialWorkbench?:typeof import("./app/WorkbenchRoutes").default)=>{
   root.replaceChildren();
   createRoot(root).render(application(initialWorkbench));
  };
  // Avoid committing a Suspense fallback and its delayed reveal on a direct
  // route. A failed import still reaches the existing reload/error boundary.
  void import("./app/WorkbenchRoutes").then(module=>mount(module.default),()=>mount());
 }
}