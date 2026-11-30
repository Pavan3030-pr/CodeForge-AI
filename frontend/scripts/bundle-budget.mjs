import {readdir,readFile} from "node:fs/promises";
import {gzipSync} from "node:zlib";
const files=await readdir("dist/assets");const sizes={js:0,css:0};
for(const file of files){const ext=file.split(".").at(-1);if(ext==="js"||ext==="css")sizes[ext]+=gzipSync(await readFile("dist/assets/"+file)).byteLength;}
console.log("Gzip bundle sizes:",sizes);
if(sizes.js>110*1024||sizes.css>20*1024)throw new Error("Frontend asset budget exceeded.");
