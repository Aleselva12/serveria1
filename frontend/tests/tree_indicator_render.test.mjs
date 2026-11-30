import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import ts from 'typescript';
import React from 'react';
import {create,act} from 'react-test-renderer';
const require=createRequire(import.meta.url);
const url=code=>'data:text/javascript;base64,'+Buffer.from(code).toString('base64');
const compile=path=>ts.transpileModule(readFileSync(new URL(path,import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext,jsx:ts.JsxEmit.ReactJSX}}).outputText.replace(/from "(react(?:\/jsx-runtime)?)"/g,(_,name)=>'from '+JSON.stringify(pathToFileURL(require.resolve(name)).href));
const plan=JSON.parse(readFileSync(new URL('../src/tree/cora-plan.snapshot.json',import.meta.url),'utf8'));
const evidence=url(compile('../src/tree/roadmapEvidence.ts'));
const {default:Constellation}=await import(url(compile('../src/tree/Constellation.tsx').replace(/from "\.\/roadmapEvidence"/g,'from '+JSON.stringify(evidence)).replace(/import planSource from "\.\/cora-plan.snapshot.json";/,'const planSource='+JSON.stringify(plan)+';')));
const {developmentIndicator,verificationIndicator}=await import(evidence);
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
test('focused SVG gives each star, planet and moon two accessible scoped indicators',async()=>{
 const nodes=[{id:'s',title:'Stella',classification:'star',status:'present'},{id:'p',parent:'s',title:'Pianeta',classification:'planet',status:'partial'},{id:'m',parent:'p',title:'Luna',classification:'moon',status:'planned'}];
 let r;
 try{
  await act(async()=>{r=create(React.createElement(Constellation,{nodes,selected:'s',focusId:'s',onSelect:()=>{},priority:()=> 'unverified',visible:()=>true,counts:{stars:1,planets:1,moons:1,future:1},indicators:n=>({development:developmentIndicator(n),verification:verificationIndicator(n,null,null,{})})}));});
  const points=r.root.findAll(n=>Boolean(n.props['data-node']));
  assert.equal(points.length,3);
  for(const point of points){
   assert.match(point.props['aria-label'],/Sviluppo:.*Collaudi:/);
   assert.equal(point.findByProps({className:'rm2-svg-indicators'}).findAllByType('circle').length,2);
  }
  assert.match(points.find(p=>p.props['data-node']==='p').props['aria-label'],/Sviluppo parziale/);
  assert.match(points.find(p=>p.props['data-node']==='m').props['aria-label'],/Non implementato/);
 }finally{if(r)await act(async()=>r.unmount());}
});
test('summary and graph expose exactly the same filtered stars',async()=>{
 let r;
 const visible=node=>node.id==="T7";
 try{
  await act(async()=>{r=create(React.createElement(Constellation,{nodes:plan.nodes,selected:'T7',onSelect:()=>{},priority:()=> 'unverified',visible,counts:{stars:1,planets:13,moons:40,future:0}}));});
  const families=r.root.findAllByProps({className:"rm3-family-toggle"});
  assert.equal(families.length,1);
  await act(async()=>families[0].props.onClick());
  const summarized=r.root.findAll(n=>n.type==="button"&&n.props.className?.startsWith("rm3-star "));
  assert.equal(summarized.length,1);
  const albero=r.root.findAllByType("button").find(b=>b.children.includes("Albero"));
  await act(async()=>albero.props.onClick());
  const graphicStars=r.root.findAll(n=>n.type==="g"&&plan.nodes.find(p=>p.id===n.props["data-node"])?.classification==="star");
  assert.deepEqual(graphicStars.map(star=>star.props["data-node"]),["T7"]);
 }finally{if(r)await act(async()=>r.unmount());}
});
