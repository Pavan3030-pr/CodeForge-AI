export function Brand(){return <span className="brand"><span className="brand-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><path d="M4 16 14 4a3 3 0 0 1 4 0l10 12-5 6-7-8-4 5 4 5-4 5L4 20Z" stroke="currentColor" strokeWidth="3.1" strokeLinejoin="round" strokeLinecap="round"/></svg></span><span>CodeForge <span className="editorial-ai">AI</span></span></span>}

/** Use the visible brand text as the link name at every responsive breakpoint. */
export function BrandLink({className}:{className?:string}){return <a className={className} href="#/"><Brand/></a>}
