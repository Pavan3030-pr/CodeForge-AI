import {useEffect,useRef,useState} from "react";
import {Search,ArrowRight,X} from "lucide-react";
import type {Route} from "../app/routes";
export type Command={route:Route;title:string;description:string};
export function CommandPalette({commands,onNavigate}:{commands:Command[];onNavigate:(route:Route)=>void}){
 const dialog=useRef<HTMLDialogElement>(null),trigger=useRef<HTMLButtonElement>(null),input=useRef<HTMLInputElement>(null);
 const [query,setQuery]=useState("");const [active,setActive]=useState(0);
 const matches=commands.filter(c=>(c.title+" "+c.description).toLowerCase().includes(query.trim().toLowerCase()));
 function open(){setQuery("");setActive(0);dialog.current?.showModal();input.current?.focus();}
 function close(){dialog.current?.close();trigger.current?.focus();}
 useEffect(()=>{function keyboard(e:KeyboardEvent){if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){e.preventDefault();if(dialog.current?.open)dialog.current.close();else{setQuery("");setActive(0);dialog.current?.showModal();input.current?.focus();}}}window.addEventListener("keydown",keyboard);return()=>window.removeEventListener("keydown",keyboard);},[]);
 function choose(route:Route){close();onNavigate(route);}
 return <><button ref={trigger} className="command-trigger button secondary compact" onClick={open} aria-label="Search workspace commands" aria-keyshortcuts="Meta+K Control+K" title="Search workspace (⌘/Ctrl K)"><Search size={16}/><span>Search</span></button><dialog ref={dialog} className="command-dialog" aria-labelledby="command-title" onClose={()=>trigger.current?.focus()} onClick={e=>{if(e.target===dialog.current)close();}}><div className="command-head"><h2 id="command-title">Go to workspace</h2><button className="icon-button" aria-label="Close search" onClick={close}><X size={18}/></button></div><div className="command-input"><Search size={19}/><input ref={input} aria-label="Search commands" value={query} placeholder="Find a page or workflow…" onChange={e=>{setQuery(e.target.value);setActive(0)}} onKeyDown={e=>{if(e.key==="ArrowDown"){e.preventDefault();setActive(i=>Math.min(i+1,Math.max(matches.length-1,0)));}if(e.key==="ArrowUp"){e.preventDefault();setActive(i=>Math.max(0,i-1));}if(e.key==="Enter"&&matches[active]){e.preventDefault();choose(matches[active].route);}}}/></div><div className="command-results" aria-label="Matching commands">{matches.map((c,i)=><button key={c.route} className={active===i?"active":""} onMouseEnter={()=>setActive(i)} onClick={()=>choose(c.route)}><span><strong>{c.title}</strong><small>{c.description}</small></span><ArrowRight size={16}/></button>)}{!matches.length&&<p className="muted">No matching commands.</p>}</div><footer>↑ ↓ Navigate · Enter Open · Esc Close</footer></dialog></>;
}
