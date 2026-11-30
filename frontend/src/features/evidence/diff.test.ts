import {describe,it,expect} from "vitest";import {parseDiff} from "./diff";
describe("unified patch parsing",()=>{
 it("aligns replacement and context with exact line numbers",()=>{const p=parseDiff("@@ -10,2 +20,2 @@\n-old\n+new\n context");expect(p.structured).toBe(true);expect(p.rows[1]).toEqual({left:{number:10,text:"old",kind:"removed"},right:{number:20,text:"new",kind:"added"}});expect(p.rows[2]?.right.number).toBe(21);});
 it("counts unequal replacements",()=>{const p=parseDiff("@@ -1 +1,2 @@\n-old\n+new\n+extra");expect(p.added).toBe(2);expect(p.removed).toBe(1);expect(p.rows[2]?.left.kind).toBe("empty");});
 it("preserves raw non-diff input",()=>expect(parseDiff("+reference").structured).toBe(false));
 it("does not count file headers",()=>{const p=parseDiff("diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-old\n+new");expect(p.added).toBe(1);expect(p.removed).toBe(1);});
 it("resets line positions for subsequent hunks",()=>{const p=parseDiff("@@ -1 +1 @@\n-a\n+b\n@@ -50 +51 @@\n-c\n+d");expect(p.rows[3]?.left.number).toBe(50);expect(p.rows[3]?.right.number).toBe(51);});
});