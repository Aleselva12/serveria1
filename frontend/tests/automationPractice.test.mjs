import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import React from "react";
import { act, create } from "react-test-renderer";
import ts from "typescript";

globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const react=pathToFileURL(createRequire(import.meta.url).resolve("react")).href;
const src=await readFile(new URL("../src/components/automations/Practice.tsx",import.meta.url),"utf8");
const out=ts.transpileModule(src+'\nexport { exercises };',{compilerOptions:{
  target:ts.ScriptTarget.ES2022, module:ts.ModuleKind.ES2022, jsx:ts.JsxEmit.React
}}).outputText.replace('from "react"','from '+JSON.stringify(react));
const {default:Practice,exercises}=await import("data:text/javascript;base64,"+
  Buffer.from("import React from "+JSON.stringify(react)+";\n"+out).toString("base64"));
const text=node=>typeof node==="string"?node:node.children.map(text).join("");

test("ten exercises: retry, correct five, revisit, reset",async()=>{
  let ui;
  await act(async()=>{ui=create(React.createElement(Practice));});
  const click=name=>act(async()=>ui.root.findAllByType("button").find(b=>
    b.props["aria-label"]===name || text(b)===name).props.onClick());
  const fields=()=>ui.root.findAllByType("input");
  try{
    await click("Va bene");
    await click("Riprova");
    for(const [name,,time,message,badTime,badMessage] of exercises){
      await click(name);
      const bad=!!badTime && (time!==badTime || message!==badMessage);
      await click(bad?"Da correggere":"Va bene");
      assert.match(text(ui.root.findByProps({role:"status"})),/Esatto/);
      if(!bad){assert.equal(fields().length,0);continue;}
      await act(async()=>fields()[0].props.onChange({target:{value:time}}));
      await act(async()=>fields()[1].props.onChange({target:{value:message}}));
      assert.match(text(ui.root),/coincidono/);
    }
    await click("Fine lavoro");
    assert.equal(fields()[1].props.value,exercises[0][3]);
    assert.match(text(ui.root),/Risposte esatte 10 · Correzioni conformi 5\/5/);
    await click("Ricomincia");
    assert.match(text(ui.root),/Risposte esatte 0 · Correzioni conformi 0\/5/);
  }finally{await act(async()=>ui.unmount());}
});
