export const routes=["home","workspace","repositories","factory","validation","inspector","benchmarks","diversity","reports","exports","settings"] as const;
export type Route=typeof routes[number];
export function readRoute(hash:string):Route{return routes.find(r=>r===hash.replace(/^#\/?/,""))??"home";}
export function href(route:Route){return route==="home"?"#/":"#/"+route;}