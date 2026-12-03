import type {SourceSnapshot} from "../../services/repository";
import {competition} from "../pipeline/competition";

type Signal={name:string;evidence:string[]};
type Rule=readonly [string,RegExp];
const languages:readonly Rule[]=[
 ["Python",/\.pyi?$/i],["TypeScript",/\.(?:tsx?|mts|cts)$/i],["JavaScript",/\.(?:jsx?|mjs|cjs)$/i],
 ["C++",/\.(?:cpp|cxx|cc|hpp|hxx|hh)$/i],["C",/\.c$/i],["Java",/\.java$/i],
 ["Go",/\.go$/i],["Rust",/\.rs$/i]
];
const builds:readonly Rule[]=[
 ["Python packaging",/(?:^|\/)(?:pyproject\.toml|setup\.py|setup\.cfg|requirements(?:[-.][^/]*)?\.txt)$/i],
 ["Node package manifest",/(?:^|\/)package\.json$/i],["TypeScript config",/(?:^|\/)tsconfig(?:\.[^/]+)?\.json$/i],
 ["CMake",/(?:^|\/)CMakeLists\.txt$/],["Make",/(?:^|\/)(?:GNUmakefile|Makefile)$/],
 ["Maven",/(?:^|\/)pom\.xml$/],["Gradle",/(?:^|\/)build\.gradle(?:\.kts)?$/],
 ["Go modules",/(?:^|\/)go\.mod$/],["Cargo",/(?:^|\/)Cargo\.toml$/]
];
const tests:readonly Rule[]=[
 ["pytest config or fixture",/(?:^|\/)(?:pytest\.ini|conftest\.py)$/i],
 ["Python test naming",/(?:^|\/)(?:test_[^/]+|[^/]+_test)\.py$/i],
 ["Vitest config",/(?:^|\/)vitest\.config\.[^/]+$/i],
 ["Jest config",/(?:^|\/)jest\.config\.[^/]+$/i],
 ["JavaScript/TypeScript test naming",/\.(?:test|spec)\.(?:[cm]?[jt]sx?)$/i],
 ["CTest config",/(?:^|\/)CTestConfig\.cmake$/i],
 ["Java test convention",/(?:^|\/)src\/test\/java\//i],
 ["Go test convention",/_test\.go$/i]
];
const ignored=/(?:^|\/)(?:node_modules|vendor|third_party|\.venv|venv|dist|build|target|\.git)(?:\/|$)/i;
function detect(paths:string[],rules:readonly Rule[]):Signal[]{
 return rules.flatMap(([name,pattern])=>{const evidence:string[]=[];for(const path of paths){if(pattern.test(path)){evidence.push(path);if(evidence.length===3)break;}}return evidence.length?[{name,evidence}]:[];});
}
/** Path evidence is advisory: it never proves build success or adapter readiness. */
export function compatibility(url:string,snapshot:SourceSnapshot){
 const paths=snapshot.files.filter(f=>f.type==="file"&&!ignored.test(f.path)).map(f=>f.path).sort();
 const pinned=url.replace(/\.git$/i,"").replace(/\/$/,"").toLowerCase()===competition.repository&&snapshot.commit.toLowerCase()===competition.ref;
 return {languages:detect(paths,languages),builds:detect(paths,builds),tests:detect(paths,tests),pinned,inspectedFiles:paths.length};
}
