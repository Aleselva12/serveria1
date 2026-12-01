import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createRequire} from "node:module";
import {pathToFileURL} from "node:url";
import ts from "typescript";
import React from "react";
import {create,act} from "react-test-renderer";
const require=createRequire(import.meta.url);
const external=name=>JSON.stringify(pathToFileURL(require.resolve(name)).href);
const read=path=>readFileSync(new URL(path,import.meta.url),"utf8");
const compile=source=>ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext,jsx:ts.JsxEmit.ReactJSX}}).outputText;
const url=code=>"data:text/javascript;base64,"+Buffer.from(code).toString("base64");
const indicatorsUrl=url(compile(read("../src/tree/NodeIndicators.tsx")).replace(/from ["']react\/jsx-runtime["']/g,"from "+external("react/jsx-runtime")));
const evidenceUrl=url(compile(read("../src/tree/roadmapEvidence.ts")));
const modelUrl=url(compile(read("../src/tree/model.ts")));
const sha="a".repeat(40),at=new Date().toISOString();
const definition=id=>({id,title:id,component:"cora",kind:"e2e",frequency:"on_release",automated:false});
let reads=0;
globalThis.__treeHealth={runtimeCommit:sha,catalog:[definition("good"),definition("bad")],latest:{good:{status:"pass",commit:sha,environment:"debian-api",at},bad:{status:"fail",commit:sha,environment:"debian-api",at}}};
globalThis.__treePlan={revision:"test",relations:[],v3:{schemaVersion:3,issues:[{id:"sample-issue",ownerNodeId:"A1"}],nodeResponsibilities:{A1:"capability"}},nodes:[{id:"tronco",title:"Tronco"},...[["T1","Supervisore"],["A1","Chat"]].map(([id,title])=>({id,title,parent:"tronco",classification:"star",priority:"minor",status:"partial",knownIssues:[],timeline:{future:[]}}))]};
globalThis.__treeApi={healthDashboard:async()=>{reads++;return globalThis.__treeHealth;}};
globalThis.__treeTransport=async()=>({ok:true,json:async()=>({platform:"server",active_commit:sha})});
globalThis.window={setInterval:()=>1};
globalThis.clearInterval=()=>{};
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
let code=compile(read("../src/tree/TreeHome.tsx"))
 .replace(/from ["']react\/jsx-runtime["']/g,"from "+external("react/jsx-runtime"))
 .replace(/from ["']react["']/g,"from "+external("react"))
 .replace(/import \{([^}]+)\} from "lucide-react";/,(_,names)=>"const "+names.split(",").map(x=>x.trim()).filter(Boolean).map(x=>x+"=()=>null").join(",")+";")
 .replace(/import planSource from .*?;/,"const planSource=globalThis.__treePlan;")
 .replace(/import \{[^}]+\} from "\.\.\/services\/api";/,"const api=globalThis.__treeApi,apiBaseUrl='';")
 .replace(/import \{ authenticatedFetch \} from .*?;/,"const authenticatedFetch=globalThis.__treeTransport;")
 .replace(/from "\.\/NodeIndicators"/g,"from "+JSON.stringify(indicatorsUrl))
 .replace(/from "\.\/roadmapEvidence"/g,"from "+JSON.stringify(evidenceUrl))
 .replace(/import \{ homeRoadmap \} from .*?;/,"const homeRoadmap={goals:[],nextWork:[]};")
 .replace(/import \{ atlasCounts, checks, isWithoutDirectCheck \} from .*?;/,`import { atlasCounts, isWithoutDirectCheck } from "${modelUrl}";const checks={T1:['good'],A1:['bad']};`)
 .replace(/import \{ closure \} from .*?;/,"const closure={};")
 .replace(/import atlasEvidence from .*?;/,`const atlasEvidence=${read("../src/tree/atlas-evidence.json")};`)
 .replace(/import acceptancePlan from .*?;/,`const acceptancePlan=${read("../src/tree/atlas-acceptance.json")};`)
 .replace(/import acceptanceEvidence from .*?;/,`const acceptanceEvidence=${read("../src/tree/atlas-acceptance-evidence.json")};`)
 .replace(/import NodeVerificationPanel from .*?;/,"const NodeVerificationPanel=props=>{globalThis.__verificationOnResults=props.onResults;return null;};")
 .replace(/import HealthTimeline from .*?;/,"const HealthTimeline=()=>null;")
 .replace(/import Constellation from .*?;/,"const Constellation=props=>{globalThis.__constellation=props;return null;};")
 .replace(/import RoadmapPriorities from .*?;/,"const RoadmapPriorities=()=>null;")
 .replace(/import \{[^}]+\} from "\.\/codeLinks";/,"const codeLinks={},pageLinks={},sourceUrl=()=>'';")
 .replace(/import "\.\/tree.css";/,"");
const TreeHome=(await import(url(code))).default;

test("visible green/red counts and filters use live evidence and never run probes",async()=>{
 let r;
 try{
  await act(async()=>{r=create(React.createElement(TreeHome));});
  const summary=r.root.findByProps({className:"rm2-health-summary"});
  const buttons=summary.findAllByType("button");
  const text=b=>b.children.filter(x=>typeof x==="string"||typeof x==="number").join("");
  assert.match(text(buttons[1]),/Verde.*1/);
  assert.match(text(buttons[2]),/Rosso.*1/);
  const content=n=>typeof n==="string"?n:n.children?.map(content).join("")||"";
  const index=()=>r.root.findByProps({className:"rm2-star-index"}).findAllByType("button");
  assert.equal(index().length,2);
  await act(async()=>buttons[2].props.onClick());
  assert.equal(index().length,1);
  assert.match(content(index()[0]),/Chat/);
  await act(async()=>buttons[1].props.onClick());
  assert.equal(index().length,1);
  assert.match(content(index()[0]),/Supervisore/);
  assert.equal(reads,1);
 }finally{if(r)await act(async()=>r.unmount());}
});

test("refresh updates the rendered verification text and colors from the shared registry",async()=>{
 let r;
 const text=n=>typeof n==="string"?n:n.children?.map(text).join("")||"";
 const original=globalThis.__treeHealth;
 try{
  globalThis.__treeHealth={...original,latest:{...original.latest,good:{...original.latest.good,status:"fail"}}};
  await act(async()=>{r=create(React.createElement(TreeHome));});
  assert.match(text(r.root.findByProps({className:"rm2-badges"})),/Rosso · non funziona/);
  globalThis.__treeHealth=original;
  const refresh=r.root.findAllByType("button").find(b=>text(b)==="Aggiorna albero");
  await act(async()=>refresh.props.onClick());
  assert.match(text(r.root.findByProps({className:"rm2-badges"})),/Verde · funziona/);
  globalThis.__treeHealth={...original,latest:{...original.latest,good:{...original.latest.good,status:"fail"}}};
  await act(async()=>globalThis.__verificationOnResults());
  assert.match(text(r.root.findByProps({className:"rm2-badges"})),/Rosso · non funziona/);
  const page=r.root.findByProps({className:"rm2-page"});
  const sections=page.children.filter(c=>typeof c!=="string");
  const sequence=sections.findIndex(c=>c.props.className==="rm2-footer-work");
  const tree=sections.findIndex(c=>c.props.className==="rm2-workspace");
  const analysis=sections.findIndex(c=>c.type.name==="RoadmapPriorities");
  const verification=sections.findIndex(c=>c.type.name==="NodeVerificationPanel");
  const refreshIndex=sections.findIndex(c=>c.type==="button"&&text(c)==="Aggiorna albero");
  assert.ok(sequence<tree&&tree<analysis&&analysis<verification&&verification<refreshIndex);
 }finally{
  globalThis.__treeHealth=original;
  if(r)await act(async()=>r.unmount());
 }
});

test("the filtered map, list and export share the same catalog counts",async()=>{
 let r,download;
 const createUrl=URL.createObjectURL,revoke=URL.revokeObjectURL,document=globalThis.document;
 try{
  URL.createObjectURL=blob=>{download=blob;return "blob:test";};
  URL.revokeObjectURL=()=>{};
  globalThis.document={createElement:()=>({click(){}})};
  await act(async()=>{r=create(React.createElement(TreeHome));});
  const search=r.root.findByProps({"aria-label":"Cerca stella, pianeta, problema o obiettivo"});
  await act(async()=>search.props.onChange({target:{value:"Chat"}}));
  assert.equal(globalThis.__constellation.counts.stars,1);
  assert.deepEqual(globalThis.__constellation.nodes.filter(globalThis.__constellation.visible).map(n=>n.id),["A1"]);
  const content=n=>typeof n==="string"?n:n.children?.map(content).join("")||"";
  const button=label=>r.root.findAllByType("button").find(b=>content(b)===label);
  await act(async()=>button("Elenco").props.onClick());
  assert.equal(r.root.findByProps({className:"rm2-list"}).findAllByType("button").length,1);
  await act(async()=>button("Esporta JSON").props.onClick());
  const exported=JSON.parse(await download.text());
  assert.equal(exported.totals.stars,2);
  assert.deepEqual(exported.view.nodeIds,["A1"]);
  assert.deepEqual(exported.view.counts,globalThis.__constellation.counts);
  assert.equal(exported.source,"frontend/src/tree/cora-plan.snapshot.json");
  assert.deepEqual(exported.atlas,globalThis.__treePlan.v3);
  assert.deepEqual(exported.acceptancePlan,JSON.parse(read("../src/tree/atlas-acceptance.json")));
  assert.deepEqual(exported.acceptanceEvidence,JSON.parse(read("../src/tree/atlas-acceptance-evidence.json")));
  assert.deepEqual(exported.verification.developmentEvidence.D5,JSON.parse(read("../src/tree/atlas-evidence.json")));
 }finally{
  if(r)await act(async()=>r.unmount());
  URL.createObjectURL=createUrl;URL.revokeObjectURL=revoke;globalThis.document=document;
 }
});
