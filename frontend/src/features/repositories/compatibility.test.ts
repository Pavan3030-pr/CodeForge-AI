import {describe,it,expect} from "vitest";
import {compatibility} from "./compatibility";
import {competition} from "../pipeline/competition";
import type {SourceSnapshot} from "../../services/repository";
const snapshot=(paths:string[],commit="a".repeat(40)):SourceSnapshot=>({commit,files:paths.map(path=>({path,type:"file",size:0}))});
const names=(signals:{name:string}[])=>signals.map(s=>s.name);
describe("repository compatibility path signals",()=>{
 it("detects mixed Python, TypeScript, C++ and Java with build and test clues",()=>{
  const r=compatibility("https://github.com/acme/repo",snapshot(["src/main.py","pyproject.toml","tests/conftest.py","src/index.ts","package.json","vitest.config.ts","cpp/main.cpp","CMakeLists.txt","CTestConfig.cmake","src/main/java/Main.java","pom.xml","src/test/java/MainTest.java"]));
  expect(names(r.languages)).toEqual(["Python","TypeScript","C++","Java"]);
  expect(names(r.builds)).toEqual(["Python packaging","Node package manifest","CMake","Maven"]);
  expect(names(r.tests)).toEqual(["pytest config or fixture","Vitest config","CTest config","Java test convention"]);
  expect(r.pinned).toBe(false);
 });
 it("does not mistake manifest presence for a test framework",()=>{
  const r=compatibility("https://github.com/acme/repo",snapshot(["package.json","pyproject.toml","pom.xml"]));
  expect(r.tests).toEqual([]);expect(r.languages).toEqual([]);
 });
 it("ignores generated and vendored sources and directory entries",()=>{
  const s=snapshot(["node_modules/lib/index.ts","vendor/foreign.cpp","target/Main.java","src/main.py"]);
  s.files.push({path:"fake.java",type:"dir",size:0});
  const r=compatibility("https://github.com/acme/repo",s);
  expect(names(r.languages)).toEqual(["Python"]);expect(r.inspectedFiles).toBe(1);
 });
 it("does not mark a different revision or repository as pinned",()=>{
  expect(compatibility(competition.repository,snapshot([],competition.ref)).pinned).toBe(true);
  expect(compatibility(competition.repository,snapshot([])).pinned).toBe(false);
  expect(compatibility("https://github.com/acme/click",snapshot([],competition.ref)).pinned).toBe(false);
 });
 it("reports deterministic bounded path evidence",()=>{
  const r=compatibility("https://github.com/acme/repo",snapshot(["d.py","c.py","b.py","a.py"]));
  expect(r.languages[0]?.evidence).toEqual(["a.py","b.py","c.py"]);
 });
 it("handles empty snapshots",()=>expect(compatibility("https://github.com/acme/repo",snapshot([]))).toEqual({languages:[],builds:[],tests:[],pinned:false,inspectedFiles:0}));
});
