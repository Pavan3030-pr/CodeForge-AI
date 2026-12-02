import { StrictMode } from "react";
import { createRoot,hydrateRoot } from "react-dom/client";
import {readRoute} from "./app/routes";
import { App } from "./app/App";
import "@fontsource-variable/manrope";
import "./styles/global.css";
import "./styles/approved-design.css";
import "./styles/editorial-reference.css";
const root = document.getElementById("root");
if (!root) throw new Error("Missing root");
const initialRoute=readRoute(location.hash);
const app=<StrictMode><App initialRoute={initialRoute}/></StrictMode>;
// Only hydrate the HTML that was actually generated at build time.
if(initialRoute==="home"&&root.dataset.prerendered==="landing"){
 hydrateRoot(root,app);
}else{
 root.replaceChildren();
 createRoot(root).render(app);
}