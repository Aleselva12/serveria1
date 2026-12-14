import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { pathToFileURL } from 'node:url';
import React from 'react';
import { act, create } from 'react-test-renderer';
import ts from 'typescript';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const reactUrl = pathToFileURL(createRequire(import.meta.url).resolve('react')).href;
const source = await readFile(new URL('../src/components/AutomationRegister.tsx', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
}).outputText
  .replace('from "react"', 'from ' + JSON.stringify(reactUrl))
  .replace('import { api } from "../services/api";', 'const api=globalThis.libraryApi; class ApiError extends Error {}');


const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');

test('opening evidence never saves a proposal and explicit approval refreshes the decision', async () => {
  const calls = [];
  const stamp = '2026-12-14T08:00:00Z';
  globalThis.libraryApi = {
    automationEvidence: async id => ({
      literal:{id,title:'Ordini',draft_version:2,created_at:stamp,mode:'live',status:'succeeded',origin:'manual'},
      report:{counts:{done:2},outputs:[],failed:[]},deliveries:[],
      proposals:[{node:'end',scope:'aziendale',title:'Preferenza',content:'Telo blu',fingerprint:'abc',
        decision:calls.length ? {fingerprint:'abc',card_id:'card',state:'approved',decided_at:stamp}:null}],
    }),
    reviewProposal: async (...args)=>calls.push(args),
  };
  const {default:Register}=await import('data:text/javascript;base64,'+Buffer.from('import React from "'+reactUrl+'";\n'+compiled).toString('base64'));
  let view;
  await act(async()=>{view=create(React.createElement(Register,{source:'run'}));});
  try {
    const button=name=>view.root.findAllByType('button').find(node=>text(node)===name);
    await act(async()=>button('Fonte automatica').props.onClick());
    assert.equal(calls.length,0);
    assert.equal(text(view.root.findByType('blockquote')),'Telo blu');
    await act(async()=>button('Approva e salva').props.onClick());
    assert.deepEqual(calls,[['run','end','abc','approve']]);
    assert.equal(button('Approva e salva'),undefined);
  } finally {await act(async()=>view.unmount());}
});
