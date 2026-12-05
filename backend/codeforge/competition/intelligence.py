"""Bounded, inspectable source retrieval and independent candidate review."""
import ast
import json
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from .baseline import REPOSITORY, checked
from .generation_protocol import citation_inventory, resolve_citations

@dataclass(frozen=True)
class Segment:
    path: str
    start: int
    end: int
    text: str

    @cached_property
    def text_terms(self):
        return frozenset(terms(self.text))

    @cached_property
    def path_terms(self):
        return frozenset(terms(self.path))

def terms(text):
    return set(re.findall(r"[a-z][a-z0-9_]{2,}", text.lower())) - {
        "the", "and", "for", "with", "from", "that", "this", "must", "should", "return", "feature", "click"}

def index(root):
    segments=[]
    for pattern in ("src/click/**/*.py", "tests/**/*.py", "docs/**/*.rst", "docs/**/*.md"):
        for path in sorted(root.glob(pattern)):
            if path.is_symlink() or path.stat().st_size>500000:
                continue
            rel=path.relative_to(root).as_posix()
            lines=path.read_text(encoding="utf-8",errors="replace").splitlines()
            # Bounded contiguous excerpts retain exact line provenance.
            for offset in range(0,len(lines),45):
                segments.append(Segment(rel,offset+1,min(offset+45,len(lines)),"\n".join(lines[offset:offset+45])))
    return segments

def symbols(root, file):
    tree=ast.parse((root/file).read_text())
    result=[]
    for node in tree.body:
        if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
            result.append(f"{node.name}:{node.lineno}-{node.end_lineno}")
            if isinstance(node,ast.ClassDef):
                result.extend(f"{node.name}.{n.name}:{n.lineno}-{n.end_lineno}" for n in node.body
                    if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)))
    return result

def retrieve(segments, query, focus, limit=11500):
    words=terms(query)
    def rank(s):
        return len(words & s.text_terms)*3 + (4 if s.path==focus else 0) + len(words & s.path_terms)
    ranked=sorted(((rank(s),s) for s in segments),key=lambda pair:(-pair[0],pair[1].path,pair[1].start))
    selected=[]
    used=0
    for score,s in ranked:
        if score==0:
            break
        block=f"\n[{s.path}:{s.start}-{s.end}]\n{s.text}\n"
        if used+len(block)>limit:
            continue
        selected.append(s)
        used+=len(block)
        if len(selected)>=24:
            break
    return selected

def render(segments):
    return "".join(f"\n[{s.path}:{s.start}-{s.end}]\n{s.text}\n" for s in segments)

def upstream_snapshot(target,budget=None):
    """Resolve the official repository HEAD once; never execute upstream code."""
    target.mkdir()
    def step(args):
        return checked(args,cwd=target,timeout=budget.seconds(180) if budget else 180)
    step(["git","init"])
    step(["git","remote","add","origin",REPOSITORY])
    step(["git","-c","http.followRedirects=false","fetch","--depth=1","origin","HEAD"])
    sha=step(["git","rev-parse","FETCH_HEAD"])
    if not re.fullmatch(r"[a-f0-9]{40}",sha):
        raise RuntimeError("Invalid upstream commit")
    step(["git","-c","core.hooksPath=/dev/null","checkout","--detach",sha])
    return sha

def review_excerpts(segments, spec, limit=10000):
    """Reserve space for requirement-specific evidence before global ranking."""
    queries=[spec.title,*spec.requirements]
    selected=[]
    used=0
    # Per-query retrieval protects less common requirement terms from dominant title terms.
    groups=[retrieve(segments,q,"",max(1,limit//len(queries))) for q in queries]
    for group in [*groups,retrieve(segments," ".join(queries),"",limit)]:
        for segment in group:
            size=len(render([segment]))
            if segment in selected or used+size>limit or len(selected)>=24:
                continue
            selected.append(segment)
            used+=size
    return selected

def review_candidate(provider, budget, spec, segments, upstream_sha, prior):
    selected=review_excerpts(segments,spec)
    if not selected:
        raise ValueError("No upstream evidence retrieved")
    inventory=citation_inventory(selected)
    prompt=("Review proposed NEW feature against untrusted upstream source excerpts at commit "+upstream_sha+
        ". Reject existing behavior, bug fixes, unsafe tasks or semantic duplicates of prior accepted specs. "
        "Return JSON {verdict: novel|existing|duplicate|unsafe|uncertain, rationale:string, citation_ids:[\"E1\"]}. "
        "Select only IDs in the supplied evidence inventory; never invent or narrow line ranges. Novel means no matching behavior found in reviewed excerpts; uncertainty must be explicit. "
        "\nEvidence inventory (ID maps to exact source excerpt): "+json.dumps(inventory)+
        "\nCandidate: "+spec.model_dump_json()+"\nPrior: "+json.dumps(prior)+"\nExcerpts:"+render(selected))
    response=provider.generate("independent novelty and diversity reviewer",prompt,budget)
    verdict=response.get("verdict")
    rationale=response.get("rationale")
    citations=resolve_citations(response,inventory)
    allowed={(s.path,s.start,s.end) for s in selected}
    if verdict not in {"novel","existing","duplicate","unsafe","uncertain"} or not isinstance(rationale,str) or not rationale.strip() or not isinstance(citations,list) or not citations:
        raise ValueError("Invalid novelty review")
    if any(not isinstance(c,dict) or (c.get("path"),c.get("start"),c.get("end")) not in allowed for c in citations):
        raise ValueError("Unverifiable upstream citation")
    return {"verdict":verdict,"rationale":rationale[:2000],"citations":citations,
            "upstream_commit":upstream_sha,"screened_excerpts":[{"path":s.path,"start":s.start,"end":s.end} for s in selected],
            "scope":"requirement-aware source/test/docs excerpts; model-assisted screening, not exhaustive proof"}
