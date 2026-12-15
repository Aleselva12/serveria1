import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { promisify } from "node:util";
import { build } from "vite";

const chrome=["/usr/bin/google-chrome","/usr/bin/chromium"].find(path=>existsSync(path));
test("automazioni nel browser, raccolte e mappa su telefono e desktop",{skip:!chrome},async()=>{
  const temp=await mkdtemp(join(tmpdir(),"cora-ui-"));
  try{
    await build({configFile:false,logLevel:"error",define:{"process.env.NODE_ENV":JSON.stringify("production")},
      build:{outDir:temp,lib:{entry:fileURLToPath(new URL("./automationBrowser.tsx",import.meta.url)),
        name:"AutomationTest",formats:["iife"],fileName:()=>"test.js",cssFileName:"test"}}});
    const page=join(temp,"test.html");
    await writeFile(page,'<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="test.css"><body><div id="root"></div><script src="test.js"></script>');
    for(const width of [390,1280]){
      const {stdout}=await promisify(execFile)(chrome,["--headless","--disable-gpu","--disable-background-networking",
        "--no-first-run","--user-data-dir="+join(temp,"browser-"+width),"--window-size="+width+",900",
        "--virtual-time-budget=7000","--dump-dom",pathToFileURL(page).href],{timeout:30000,maxBuffer:5000000});
      assert.equal(stdout.match(/data-test="([^"]*)"/)?.[1],"ok",width+" px: "+stdout.match(/<body[^>]*>/)?.[0]);
    }
  }finally{await rm(temp,{recursive:true,force:true,maxRetries:3});}
});
