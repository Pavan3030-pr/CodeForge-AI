import {describe,it,expect} from "vitest";
import {manifestSignals,candidates} from "./deepScan";
describe("manifest analysis",()=>{
 it("reads declared package dependencies, not scripts or descriptions",()=>expect(manifestSignals("package.json",JSON.stringify({description:"jest",scripts:{test:"mocha"},devDependencies:{vitest:"1",typescript:"5"},workspaces:["packages/*"]}))).toEqual(["Node package manifest","Node workspaces declared","TypeScript","Vitest"]));
 it("rejects malformed package manifests",()=>{expect(()=>manifestSignals("package.json","{")).toThrow();expect(()=>manifestSignals("package.json","[]")).toThrow();});
 it("identifies Maven modules and JUnit declarations without XML comments",()=>expect(manifestSignals("pom.xml","<project><modules><module>app</module></modules><artifactId>junit-jupiter</artifactId><!-- <artifactId>other</artifactId> --></project>")).toEqual(["JUnit declaration","Maven modules declared","Maven project"]));
 it("detects Python configuration",()=>expect(manifestSignals("pyproject.toml","[build-system]\n[tool.pytest.ini_options]")).toEqual(["Python build-system configuration","pytest declaration or configuration"]));
 it("detects CMake tests",()=>expect(manifestSignals("CMakeLists.txt","project(example)\nenable_testing()\nfind_package(GTest REQUIRED)")).toEqual(["CMake project","CTest configuration signal","GoogleTest configuration signal"]));
 it("prioritizes root manifests and excludes generated dependencies",()=>expect(candidates({commit:"a".repeat(40),files:["z/pom.xml","package.json","vendor/package.json","a/pyproject.toml","src/a.py"].map(path=>({path,type:"file",size:1}))}).map(f=>f.path)).toEqual(["package.json","a/pyproject.toml","z/pom.xml"]));
});
