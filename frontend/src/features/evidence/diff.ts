export type DiffLine={number:number|null;text:string;kind:"context"|"removed"|"added"|"meta"|"empty"};
export type DiffRow={left:DiffLine;right:DiffLine};
const empty:DiffLine={number:null,text:"",kind:"empty"};
export function parseDiff(patch:string):{rows:DiffRow[];structured:boolean;added:number;removed:number}{
 const rows:DiffRow[]=[];let old=0,next=0,inside=false,structured=false,added=0,removed=0;let minus:DiffLine[]=[],plus:DiffLine[]=[];
 const flush=()=>{for(let i=0;i<Math.max(minus.length,plus.length);i++)rows.push({left:minus[i]??empty,right:plus[i]??empty});minus=[];plus=[];};
 for(const line of patch.replace(/\r\n/g,"\n").split("\n")){
  const hunk=/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
  if(hunk){flush();structured=true;inside=true;old=Number(hunk[1]);next=Number(hunk[2]);rows.push({left:{number:null,text:line,kind:"meta"},right:empty});continue;}
  if(line.startsWith("diff --git ")||line.startsWith("index ")||!inside||line.startsWith("\\ No newline")){flush();if(line.startsWith("diff --git "))inside=false;rows.push({left:{number:null,text:line,kind:"meta"},right:empty});continue;}
  if(line.startsWith("-")){minus.push({number:old++,text:line.slice(1),kind:"removed"});removed++;continue;}
  if(line.startsWith("+")){plus.push({number:next++,text:line.slice(1),kind:"added"});added++;continue;}
  flush();if(line.startsWith(" ")){const content=line.slice(1);rows.push({left:{number:old++,text:content,kind:"context"},right:{number:next++,text:content,kind:"context"}});}else if(line)rows.push({left:{number:null,text:line,kind:"meta"},right:empty});
 }flush();return {rows,structured,added,removed};
}
