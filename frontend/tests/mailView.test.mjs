import assert from "node:assert/strict";
import {test} from "node:test";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {pathToFileURL} from "node:url";
import ts from "typescript";
import React from "react";
import {create,act} from "react-test-renderer";
const require=createRequire(import.meta.url);
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
let calls=[], resolveDetail;
const message={account:"a",id:"m",email:"a@example.com",subject:"Account A message",sender:"sender",timestamp:12345,snippet:"preview",body:"body"};
globalThis.__mailRequest=async(path,body)=>{
 calls.push({path,body});
 if(path==="/summary/destination")return body;
 if(path==="/accounts")return {accounts:[],webAuth:{available:false}};
 if(path.includes("/accounts/a/messages/"))return new Promise(r=>{resolveDetail=r;});
 if(path==="/summary/latest")return {job:null,pending:null,nightly:{time:"03:00",timezone:"Europe/Rome"}};
 if(path==="/summary")return {accepted:true,job:{status:"unavailable",selection:"all",scope:"inbox",trigger:"manual",summary:null,notice:"Worker OFF",coverage:"20 messages",finished_at:"2026-11-15T03:10:00Z"},pending:null,nightly:{time:"03:00",timezone:"Europe/Rome"}};
 return {messages:path.includes("selection=b")?[]:[message],errors:{},next:{}};
};
const compile = code => {
 const js=ts.transpileModule(code,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;
 const linked=js.replaceAll('"react"',JSON.stringify(pathToFileURL(require.resolve("react")).href)).replaceAll('"react/jsx-runtime"',JSON.stringify(pathToFileURL(require.resolve("react/jsx-runtime")).href));
 return "data:text/javascript;base64,"+Buffer.from(linked).toString("base64");
};
const deviceId="12345678-4321-4321-a123-123456789012";
globalThis.__deliveries=async()=>({devices:[{id:deviceId,label:"Telefono test"}]});
const devices=await readFile(new URL("../src/components/automations/Delivery.tsx",import.meta.url),"utf8");
const deviceUrl=compile(devices.replace('import { EVENT_LABELS } from "./model";','const EVENT_LABELS={};').replace(/import \{ toolsApi[^;]+;/,"const toolsApi={deliveries:globalThis.__deliveries};"));
let source=await readFile(new URL("../src/components/Mail.tsx",import.meta.url),"utf8");
source=source.replace(/import \{ mailRequest[^;]+;/,"const mailRequest=globalThis.__mailRequest;").replace('import "./Mail.css";',"");
source=source.replace('"./automations/Delivery"',JSON.stringify(deviceUrl));
const {default:Mail}=await import(compile(source));
const flush=()=>new Promise(r=>setImmediate(r));
test("Mail scopes summaries, survives offline worker and suppresses stale account details",async()=>{
 let view;await act(async()=>{view=create(React.createElement(Mail));await flush();});
 const buttons=()=>view.root.findAllByType("button");
 await act(async()=>{await buttons().find(b=>b.children.includes("Riepilogo IA dell’ambito")).props.onClick();});
 assert.deepEqual(calls.find(c=>c.path==="/summary").body,{selection:"all",scope:"inbox"});
 assert.match(JSON.stringify(view.toJSON()),/Worker OFF/);
 await act(async()=>{buttons().find(b=>b.props["aria-pressed"]!==undefined).props.onClick();await flush();});
 await act(async()=>{view.root.findAllByType("select")[0].props.onChange({target:{value:"b"}});await flush();});
 await act(async()=>{resolveDetail({...message,subject:"STALE SECRET FROM A"});await flush();});
 assert.doesNotMatch(JSON.stringify(view.toJSON()),/STALE SECRET FROM A/);
 assert.ok(calls.some(c=>c.path.includes("selection=b")));
 await act(async()=>view.unmount());
});


test("Morning delivery stores the selected browser only after saving",async()=>{
 let view;
 await act(async()=>{view=create(React.createElement(Mail));await flush();});
 const pick=view.root.findAllByType("select").find(s=>s.findAllByType("option").some(o=>o.props.value===deviceId));
 assert.ok(pick);
 await act(async()=>{pick.props.onChange({target:{value:deviceId}});});
 assert.equal(calls.filter(c=>c.path==="/summary/destination").length,0);
 await act(async()=>{view.root.findAllByType("button").find(b=>b.children.includes("Salva destinazione")).props.onClick();await flush();});
 assert.deepEqual(calls.filter(c=>c.path==="/summary/destination").map(c=>c.body),[{target:deviceId}]);
 await act(async()=>view.unmount());
});
