import {describe,it,expect} from "vitest";
import {parsePolicyComparison} from "./policy";
import {competition} from "../pipeline/competition";
import type {Evidence} from "./model";
const task={id:"click-task-001",title:"Feature",family:"Business rules",difficulty:"easy" as const,requirements:["Test"],referencePatch:"",testPatch:"",checks:[],mutantsKilled:0,mutantsTotal:3,repeatsPassed:0,repeatsTotal:3,status:"pending" as const};
const e:Evidence={schemaVersion:1,runId:"run",repository:competition.repository,commit:competition.ref,tasks:[task],benchmarks:[],provenance:{manifestSha256:"a".repeat(64),fixtureOnly:false}};
const row={taskId:task.id,policy:"single_attempt",outcome:"rejected",tokens:100,durationMs:20};
const repair={...row,policy:"bounded_repair",outcome:"accepted"};
const report={method:"paired fixed-cap repair policy comparison",base_commit:competition.ref,source_manifest_sha256:"a".repeat(64),fixture_source:false,model:"model",tokens_per_candidate:1000,seconds_per_candidate:60,tasks:[task.id],expected_attempts:2,records:[row,repair]};
describe("policy experiment evidence",()=>{
 it("recomputes a matched pair and totals",()=>{const r=parsePolicyComparison({...report,summary:{fabricated:true}},e);expect(r.pairs[0]?.comparison).toBe("repair improved");expect(r.summary[1]).toMatchObject({accepted:1,tokens:100});});
 it("distinguishes missing, error, tie and regression",()=>{
  for(const [records,want] of [[[row],"incomplete"],[[row,{...repair,outcome:"error"}],"inconclusive"],[[row,{...repair,outcome:"rejected"}],"same"],[[{...row,outcome:"accepted"},{...repair,outcome:"rejected"}],"repair regressed"]] as const)expect(parsePolicyComparison({...report,records},e).pairs[0]?.comparison).toBe(want);
 });
 it("rejects source, fixture, inventory, duplicate and malformed rows",()=>{
  for(const v of [{...report,source_manifest_sha256:"b".repeat(64)},{...report,fixture_source:true},{...report,tasks:["missing"]},{...report,records:[row,row]},{...report,records:[{...row,tokens:-1}]},{...report,expected_attempts:3}])expect(()=>parsePolicyComparison(v,e)).toThrow();
 });
});
