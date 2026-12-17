import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { pathToFileURL } from 'node:url';
import React from 'react';
import { act, create } from 'react-test-renderer';
import ts from 'typescript';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const require = createRequire(import.meta.url);
const reactUrl = JSON.stringify(pathToFileURL(require.resolve('react')).href);
const iconsUrl = JSON.stringify(pathToFileURL(require.resolve('lucide-react')).href);
const load = async (path, swap) => {
  let code = ts.transpileModule(await readFile(new URL(path, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
  }).outputText;
  code = 'import React from ' + reactUrl + ';\n' + code.replace('from "react"', 'from ' + reactUrl).replace('from "lucide-react"', 'from ' + iconsUrl);
  for (const [a, b] of swap) code = code.replace(a, b);
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
};
const hook = await load('../src/services/usePermanentContext.ts', [['import { api } from "./api";', 'const api={systemContext:()=>globalThis.profileApi.systemContext(),saveSystemContext:(c,v)=>globalThis.profileApi.saveSystemContext(c,v)};']]);
globalThis.profileHook = hook.usePermanentContext;
const { default: OwnerProfile, PROFILE_LIMIT } = await load('../src/components/OwnerProfile.tsx',
  [['import { usePermanentContext } from "../services/usePermanentContext";', 'const usePermanentContext=globalThis.profileHook;']]);
const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');

test('the profile loads, counts characters, warns past the limit and saves with its version', async () => {
  const saves = [];
  globalThis.profileApi = {
    systemContext: async () => ({ content: 'Ale gioca a scacchi.', version: 3, updated_at: null }),
    saveSystemContext: async (content, version) => { saves.push([content, version]); return { content, version: version + 1, updated_at: '2026-12-17T20:00:00Z' }; },
  };
  let view;
  await act(async () => { view = create(React.createElement(OwnerProfile)); });
  const area = view.root.findByType('textarea');
  assert.equal(area.props.value, 'Ale gioca a scacchi.');
  assert.match(text(view.root.findByProps({ id: 'memory-profile' })), /20 \/ 2000 caratteri · versione 3/);
  assert.match(text(view.root.findByProps({ id: 'memory-profile' })), /tutti i canali/);
  await act(async () => area.props.onChange({ target: { value: 'x'.repeat(PROFILE_LIMIT + 1) } }));
  assert.match(text(view.root.findByProps({ id: 'memory-profile' })), /oltre il limite/);
  await act(async () => area.props.onChange({ target: { value: 'Ale gioca a scacchi e a FIFA.' } }));
  const button = view.root.findAll(node => node.type === 'button' && text(node).includes('Salva profilo'))[0];
  await act(async () => { await button.props.onClick(); });
  assert.deepEqual(saves, [['Ale gioca a scacchi e a FIFA.', 3]]);
  assert.match(text(view.root.findByProps({ id: 'memory-profile' })), /versione 4/);
  await act(async () => view.unmount());
});
