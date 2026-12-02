import {renderToString} from "react-dom/server";
import {Landing} from "./pages/Landing";
import {routes} from "./app/routes";

/** Build-time output of the actual landing component, never fixture execution data. */
export function renderLanding(){return renderToString(<Landing/>);}
export const workbenchRoutes=routes.filter(route=>route!=="home");
