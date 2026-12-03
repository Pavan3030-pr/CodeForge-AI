import {readdir,readFile} from "node:fs/promises";
import {gzipSync} from "node:zlib";
const files=await readdir("dist/assets");const sizes={js:0,css:0,icons:0};
const sprites=files.filter(file=>/^codeforge-icons-[a-f0-9]{16}\.svg$/.test(file));
if(sprites.length!==1)throw new Error("Expected exactly one static icon sprite.");
for(const file of files){const ext=file.split(".").at(-1);if(ext==="js"||ext==="css")sizes[ext]+=gzipSync(await readFile("dist/assets/"+file)).byteLength;}
const sprite=await readFile("dist/assets/"+sprites[0],"utf8");
if(!sprite.startsWith('<svg xmlns="http://www.w3.org/2000/svg">')||/<(?:script|foreignObject|image|use)\b|\b(?:on[a-z]+|href)\s*=/i.test(sprite))throw new Error("Non-static icon sprite.");
sizes.icons=gzipSync(sprite).byteLength;
console.log("Gzip bundle sizes:",sizes);
if(sizes.js>110*1024||sizes.css>20*1024||sizes.icons>4*1024)throw new Error("Frontend asset budget exceeded.");
