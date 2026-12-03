import {afterEach,describe,expect,it,vi} from "vitest";
import {getAudit,getEvidence,getPassport,checkHealth,checkReadiness,startRun} from "./api";
import {competitionRun} from "../features/pipeline/competition";

afterEach(()=>{vi.unstubAllGlobals();vi.useRealTimers();});
const busy=(delay="2")=>new Response(JSON.stringify({detail:"Evidence verification busy"}),{status:429,headers:{"Retry-After":delay,"Content-Type":"application/json"}});
const unavailable=()=>new Response("{}",{status:503,headers:{"Content-Type":"application/json"}});

describe("API contention policy",()=>{
 it.each([()=>getEvidence("r"),()=>getAudit("r"),()=>getPassport("r","t")])("limits evidence retry attempts",async invoke=>{
  vi.useFakeTimers();
  const fetch=vi.fn(async()=>busy());vi.stubGlobal("fetch",fetch);
  const result=expect(invoke()).rejects.toThrow("HTTP 429");
  await vi.advanceTimersByTimeAsync(4000);await result;
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(fetch.mock.calls[0]).toBeDefined();
 });
 it("does not replay writes or retry unrelated throttles",async()=>{
  const fetch=vi.fn(async()=>busy());vi.stubGlobal("fetch",fetch);
  await expect(startRun(competitionRun(500000,7200))).rejects.toThrow("HTTP 429");
  await expect(checkHealth()).rejects.toThrow("HTTP 429");expect(fetch).toHaveBeenCalledTimes(2);
 });
 it("respects long Retry-After and does not retry other status codes",async()=>{
  const fetch=vi.fn().mockImplementationOnce(async()=>busy("60")).mockImplementationOnce(async()=>unavailable());vi.stubGlobal("fetch",fetch);
  await expect(getEvidence("r")).rejects.toThrow("HTTP 429");await expect(getAudit("r")).rejects.toThrow("HTTP 503");expect(fetch).toHaveBeenCalledTimes(2);
 });
});

describe("readiness reports",()=>{
 const checks={database:true,artifactStorage:true,git:true,docker:true,providerConfiguration:true,harbor:true};
 const response=(status:number,body:unknown)=>new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json"}});
 it("reads the 503 diagnostic without calling a model",async()=>{
  vi.stubGlobal("fetch",vi.fn(async()=>response(503,{status:"not_ready",checks:{...checks,docker:false},providerConnectivity:"not_checked"})));
  expect(await checkReadiness()).toMatchObject({ready:false,checks:expect.arrayContaining([{name:"docker",passed:false}])});
 });
 it("rejects misleading readiness",async()=>{
  vi.stubGlobal("fetch",vi.fn(async()=>response(200,{status:"ready",checks:{...checks,docker:false},providerConnectivity:"not_checked"})));
  await expect(checkReadiness()).rejects.toThrow("Invalid readiness");
 });
 it("accepts consistent ready state",async()=>{
  vi.stubGlobal("fetch",vi.fn(async()=>response(200,{status:"ready",checks,providerConnectivity:"not_checked"})));
  expect((await checkReadiness()).ready).toBe(true);
 });
});
