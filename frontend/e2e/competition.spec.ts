import {test,expect} from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {competition} from "../src/features/pipeline/competition";
const runId="a".repeat(32),child="b".repeat(32);
const state={runId,status:"running",mode:"competition",cancelRequested:false,stages:[{name:"repository",status:"passed",detail:"Pinned source"}],events:[{at:"2026-11-30T08:00:00Z",stage:"repository",status:"passed",detail:"Baseline verified"}]};
const tasks=competition.families.map((family,i)=>({id:"click-task-00"+(i+1),family,title:"Fixture "+family,difficulty:"easy",requirements:["Test requirement"],referencePatch:"+ref",testPatch:"+test",checks:["baseline_feature","reference_feature","regression","repeatability"].map(name=>({name,outcome:"pass",detail:"Browser contract fixture"})),mutantsKilled:3,mutantsTotal:3,repeatsPassed:3,repeatsTotal:3,status:"accepted"}));
const evidence={schemaVersion:1,runId,repository:competition.repository,commit:competition.ref,tasks,benchmarks:[],provenance:{adapter:"click-harbor-0.25.0",submissionReady:false}};
const audit={repository:competition.repository,commit:competition.ref,harborVersion:"0.25.0",required:5,accepted:5,verified:5,fivePackageGate:true,distinctRequirementScreen:true,fixtureOnly:true,submissionReady:false,remainingReview:["Live independent review"],attempts:[],providerUsage:[],tasks:tasks.map(t=>({taskId:t.id,family:t.family,verified:true,issues:[]}))};
test("competition run uses pinned contract, history and recovery",async({page})=>{
 await page.route("**/api/v1/health",r=>r.fulfill({json:{status:"ok",mode:"competition",providerConfigured:true,adapter:"click-harbor-0.25.0"}}));
 await page.route("**/api/v1/competition/config",r=>r.fulfill({json:{...competition,mode:"competition"}}));
 await page.route("**/api/v1/runs",r=>{if(r.request().method()==="GET")return r.fulfill({json:{runs:[state]}});expect(r.request().postDataJSON()).toMatchObject({repository:competition.repository,ref:competition.ref,count:5,families:[...competition.families]});return r.fulfill({json:{runId}});});
 await page.route("**/api/v1/runs/"+runId,r=>r.fulfill({json:state}));
 await page.route("**/api/v1/runs/"+runId+"/cancel",r=>r.fulfill({json:{...state,status:"cancelled",cancelRequested:true}}));
 await page.route("**/api/v1/runs/"+runId+"/resume",r=>r.fulfill({json:{runId:child}}));
 await page.goto("/#/factory");
 await page.getByRole("button",{name:"Check connection & history"}).click();
 await expect(page.getByText("Competition backend connected · provider configured")).toBeVisible();
 await expect(page.getByRole("region",{name:"Run history"})).toBeVisible();
 await expect(page.getByRole("button",{name:"Start run"})).toBeDisabled();await page.getByLabel("Authorize this run and its provider budget").check();await page.getByRole("button",{name:"Start run"}).click();
 await page.getByRole("button",{name:"Refresh status"}).click();
 await page.getByText("Execution event history (1)").click();
 await expect(page.getByText("Baseline verified",{exact:true})).toBeVisible();
 await page.getByLabel("Confirm cancellation").check();
 await page.getByRole("button",{name:"Cancel run",exact:true}).click();
 await expect(page.getByText("Backend status: cancelled",{exact:true})).toBeVisible();
 await expect(page.getByRole("button",{name:"Resume verified checkpoints"})).toBeDisabled();await page.getByLabel("Authorize another run with the original budget").check();await page.getByRole("button",{name:"Resume verified checkpoints"}).click();
 await expect(page.getByText("Run "+child,{exact:true})).toBeVisible();
});
test("server verified package and passport, download and rejection",async({page})=>{
 await page.route("**/api/v1/runs/"+runId+"/evidence",r=>r.fulfill({json:evidence}));
 await page.route("**/api/v1/runs/"+runId+"/report",r=>r.fulfill({json:audit}));
 await page.route("**/api/v1/runs/"+runId+"/packages",r=>r.fulfill({contentType:"application/zip",body:Buffer.from([80,75,3,4,0,0])}));
 await page.route("**/api/v1/runs/"+runId+"/tasks/click-task-001/passport",r=>r.fulfill({json:{task:"click-task-001",title:tasks[0].title,family:tasks[0].family,difficulty:"easy",packageVerified:true,commit:competition.ref,repository:competition.repository,harborVersion:"0.25.0",requirements:tasks[0].requirements,nop:{reward:0},oracle:{reward:1},oracle_repeats:[{reward:1},{reward:1}],mutations:Array(3).fill({killed:true}),traceability:[{requirement:1,tests:["test_x"],nop_failed:true,oracle_passed:true}],sha256:Object.fromEntries(Array.from({length:12},(_,i)=>["file"+i,"a".repeat(64)]))}}));
 await page.goto("/#/validation");await page.getByLabel("Run ID").fill(runId);await page.getByRole("button",{name:"Fetch",exact:true}).click();
 await page.getByRole("button",{name:"Verify packages"}).click();
 await expect(page.getByText("5/5",{exact:true})).toBeVisible();
 await expect(page.getByText("Fixture evidence only. Not for submission.")).toBeVisible();
 const violations=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();expect(violations.violations).toEqual([]);
 await page.evaluate(()=>{location.hash="#/exports"});await page.getByRole("button",{name:"Verify packages"}).click();
 const d=page.waitForEvent("download");await page.getByRole("button",{name:"Download five-task Harbor ZIP"}).click();expect((await d).suggestedFilename()).toBe("codeforge-five-tasks.zip");
 await page.route("**/api/v1/runs/"+runId+"/packages",r=>r.fulfill({status:409,json:{detail:"Artifact integrity failed"}}));await page.getByRole("button",{name:"Download five-task Harbor ZIP"}).click();await expect(page.getByRole("alert").filter({hasText:"HTTP 409"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/inspector"});await page.getByRole("button",{name:"Verify passport"}).click();await expect(page.getByText("Package verified by backend · Harbor 0.25.0")).toBeVisible();
});

test("benchmark import rejects a different generation with identical task IDs",async({page})=>{
 const packageHashes={"click-task-001":{"instruction.md":"b".repeat(64)}};
 const manifestHash="a".repeat(64);
 const boundEvidence={...evidence,provenance:{...evidence.provenance,fixtureOnly:false,manifestSha256:manifestHash,packageHashes}};
 const benchmark={base_commit:competition.ref,fixture:false,source_manifest_sha256:manifestHash,tasks:["click-task-001"],models:["solver-a"],model_identities:{"solver-a":"provider-a"},package_hashes:packageHashes,budget_per_attempt:{tokens:1000,seconds:60},repetitions:1,expected_attempts:1,records:[{taskId:"click-task-001",model:"solver-a",providerModel:"provider-a",repetition:1,outcome:"pass",category:"all_requirements_passed",reward:1,tokens:800,durationMs:100,costUsd:null,fixture:false,budget:{tokens:1000,seconds:60}}]};
 await page.goto("/#/validation");
 await page.getByLabel("Import evidence JSON").setInputFiles({name:"bound.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(boundEvidence))});
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/benchmarks"});
 await page.getByLabel("Import benchmark JSON").setInputFiles({name:"wrong.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({...benchmark,source_manifest_sha256:"c".repeat(64)}))});
 await expect(page.getByRole("alert")).toContainText("manifest");
 await page.getByLabel("Import benchmark JSON").setInputFiles({name:"matching.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(benchmark))});
 await expect(page.getByText(/Manifest and package hashes match/)).toBeVisible();
 await expect(page.getByRole("heading",{name:"solver-a"})).toBeVisible();
 const efficiency=page.getByRole("region",{name:"Model efficiency"});
 await expect(efficiency.getByRole("cell",{name:"800",exact:true})).toHaveCount(2);
 await expect(efficiency.getByText("Unavailable",{exact:true})).toBeVisible();
 await expect(efficiency.getByText("0/1 costs recorded",{exact:true})).toBeVisible();
 await page.getByLabel("Import benchmark JSON").setInputFiles({name:"invalid.json",mimeType:"application/json",buffer:Buffer.from("{}")});
 await expect(page.getByRole("alert")).toBeVisible();
 await expect(page.getByRole("heading",{name:"solver-a"})).toHaveCount(0);
 await expect(page.getByText(/Manifest and package hashes match/)).toHaveCount(0);
});


test("quality report shows paired strategy evidence only for matching manifest",async({page})=>{
 const task=tasks[0]!;const manifestHash="a".repeat(64);
 const loaded={...evidence,provenance:{...evidence.provenance,manifestSha256:manifestHash,fixtureOnly:false}};
 const first={taskId:task.id,policy:"single_attempt",outcome:"rejected",tokens:300,durationMs:100};
 const policy={method:"paired fixed-cap repair policy comparison",base_commit:competition.ref,source_manifest_sha256:manifestHash,fixture_source:false,model:"model-a",tokens_per_candidate:1000,seconds_per_candidate:60,tasks:[task.id],expected_attempts:2,records:[first,{...first,policy:"bounded_repair",outcome:"accepted"}]};
 await page.goto("/#/validation");
 await page.getByLabel("Import evidence JSON").setInputFiles({name:"generation.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(loaded))});
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/reports"});
 await expect(page.getByRole("heading",{name:"Generation strategy comparison"})).toBeVisible();
 await page.getByLabel("Import policy report").setInputFiles({name:"bad.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({...policy,source_manifest_sha256:"b".repeat(64)}))});
 await expect(page.getByRole("alert")).toContainText("manifest");
 await page.getByLabel("Import policy report").setInputFiles({name:"policy-comparison.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(policy))});
 await expect(page.getByText("repair improved",{exact:true})).toBeVisible();
 await expect(page.getByRole("region",{name:"Policy outcomes"})).toBeVisible();
 await page.getByRole("button",{name:"Clear policy report"}).click();
 await expect(page.getByText("repair improved",{exact:true})).toHaveCount(0);
});


test("intelligence similarity filter separates changed constraints from duplicates",async({page})=>{
 const base={...tasks[0]!,requirements:["Preserve terminal output and allow a maximum of 20 characters"]};
 const records=[base,{...tasks[1]!,requirements:["Preserve terminal output and allow a maximum of 30 characters"]},{...tasks[2]!,requirements:base.requirements}];
 await page.goto("/#/validation");
 await page.getByLabel("Import evidence JSON").setInputFiles({name:"similarity.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({...evidence,tasks:records}))});
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/diversity"});
 await page.getByLabel("Filter similarity signals").selectOption("constraints");
 const table=page.getByRole("region",{name:"Requirement similarity pairs"});
 await expect(table.getByRole("row")).toHaveCount(3);
 await expect(table.getByText("Different constraint · review").first()).toBeVisible();
 await page.getByLabel("Filter similarity signals").selectOption("duplicates");
 await expect(table.getByRole("row")).toHaveCount(2);
 await expect(table.getByText("Review possible duplicate")).toBeVisible();
 const axe=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();
 expect(axe.violations).toEqual([]);
});


test("verified passport exposes interactive trace and observed mutation matrix",async({page})=>{
 const task=tasks[0]!;
 const feat=(passed:string[],failed:string[])=>({feature:{ids:["test_a","test_b"],passed,failed}});
 const passport={task:task.id,title:task.title,family:task.family,difficulty:"easy",packageVerified:true,commit:competition.ref,repository:competition.repository,harborVersion:"0.25.0",requirements:["First requirement","Second requirement"],nop:{reward:0,...feat([],["test_a","test_b"])},oracle:{reward:1,...feat(["test_a","test_b"],[])},oracle_repeats:[{reward:1},{reward:1}],mutations:[{killed:true,trial:feat(["test_b"],["test_a"])},{killed:true,trial:feat(["test_a"],["test_b"])},{killed:true,trial:feat([],["test_a","test_b"])}],traceability:[{requirement:1,tests:["test_a"],nop_failed:true,oracle_passed:true},{requirement:2,tests:["test_b"],nop_failed:true,oracle_passed:true}],sha256:Object.fromEntries(Array.from({length:12},(_,i)=>["file"+i,"a".repeat(64)]))};
 await page.route("**/api/v1/runs/"+runId+"/evidence",r=>r.fulfill({json:evidence}));
 await page.route("**/api/v1/runs/"+runId+"/tasks/"+task.id+"/passport",r=>r.fulfill({json:passport}));
 await page.goto("/#/validation");await page.getByLabel("Run ID").fill(runId);await page.getByRole("button",{name:"Fetch",exact:true}).click();
 await expect(page.getByRole("heading",{name:"Task validation matrix"})).toBeVisible();
 await page.evaluate(()=>{location.hash="#/inspector"});await page.getByRole("button",{name:"Verify passport"}).click();
 const matrix=page.getByRole("region",{name:"Mutation detection matrix"});
 await expect(matrix.getByRole("row")).toHaveCount(3);
 await expect(matrix.getByRole("cell",{name:"Detected",exact:true})).toHaveCount(4);
 await expect(matrix.getByRole("cell",{name:"Test passed",exact:true})).toHaveCount(2);
 await page.getByRole("button",{name:"R1",exact:true}).click();
 await expect(matrix.getByRole("row")).toHaveCount(2);
 await expect(matrix.getByText("test_a",{exact:true})).toBeVisible();
 await expect(matrix.getByText("test_b",{exact:true})).toHaveCount(0);
 await page.getByRole("button",{name:"All requirements"}).click();
 await expect(matrix.getByRole("row")).toHaveCount(3);
 const axe=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]).analyze();expect(axe.violations).toEqual([]);
});
