import {describe,it,expect} from "vitest";
import {validate,makeDraft,loadDrafts,saveDrafts} from "./model";
describe("repository drafts",()=>{
it("accepts valid source",()=>expect(validate("https://github.com/acme/shop","main")).toBeNull());
it.each(["http://github.com/acme/shop","https://github.com.evil.test/acme/shop","https://a:b@github.com/acme/shop","https://github.com/acme/shop/issues","https://github.com/acme/shop?token=x"])("rejects %s",url=>expect(validate(url,"main")).not.toBeNull());
it.each(["","../main","main//feature","main.lock","main/"])("rejects ref %s",ref=>expect(validate("https://github.com/acme/shop",ref)).not.toBeNull());
it("normalizes source",()=>expect(makeDraft(" https://github.com/acme/shop/ ","main").url).toBe("https://github.com/acme/shop"));
it("recovers from corrupt storage",()=>expect(loadDrafts({getItem:()=>"{"})).toEqual([]));
it("rejects malformed drafts",()=>expect(loadDrafts({getItem:()=>"[null,{},42]"})).toEqual([]));
it("round trips drafts",()=>{let data="";const d=makeDraft("https://github.com/acme/shop","main");saveDrafts({setItem:(_,v)=>{data=v}},[d]);expect(loadDrafts({getItem:()=>data})).toEqual([d]);});
});