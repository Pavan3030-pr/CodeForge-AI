export type Draft = {url:string; ref:string; createdAt:string};
export function validate(url:string, ref:string):string|null {
  try { const u=new URL(url.trim()); if(u.protocol!=="https:"||u.hostname!=="github.com"||u.port||u.username||u.password||u.search||u.hash||!/^\/[\w.-]+\/[\w.-]+\/?$/.test(u.pathname)) return "Use a GitHub HTTPS repository URL."; }
  catch {return "Enter a valid GitHub repository URL.";}
  if(!/^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$/.test(ref.trim())||ref.includes("..")||ref.includes("//")||ref.endsWith("/")||ref.endsWith(".")||ref.split("/").some(p=>p.startsWith(".")||p.endsWith(".lock"))) return "Enter a valid branch, tag or commit SHA.";
  return null;
}
export function makeDraft(url:string,ref:string,now=new Date()):Draft {const error=validate(url,ref);if(error)throw new Error(error);return {url:url.trim().replace(/\/$/,""),ref:ref.trim(),createdAt:now.toISOString()};}
const key="codeforge.drafts.v1";
export function loadDrafts(storage:Pick<Storage,"getItem">):Draft[]{try{const raw:unknown=JSON.parse(storage.getItem(key)??"[]");if(!Array.isArray(raw))return [];return raw.filter((d):d is Draft=>d!==null&&typeof d==="object"&&typeof d.url==="string"&&typeof d.ref==="string"&&typeof d.createdAt==="string"&&!validate(d.url,d.ref));}catch{return [];}}
export function saveDrafts(storage:Pick<Storage,"setItem">,drafts:Draft[]){storage.setItem(key,JSON.stringify(drafts));}
const scanPrefix="codeforge.scan.v1:";
export const scanKey=(draft:Draft)=>scanPrefix+draft.url+"@"+draft.ref;
/** Remove reports belonging to deleted drafts, including orphaned records. */
export function pruneScans(storage:Pick<Storage,"length"|"key"|"removeItem">,drafts:Draft[]){const keep=new Set(drafts.map(scanKey));for(let i=storage.length-1;i>=0;i--){const k=storage.key(i);if(k?.startsWith(scanPrefix)&&!keep.has(k))storage.removeItem(k);}}
