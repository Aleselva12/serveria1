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
const source = await readFile(new URL('../src/components/modelsHub/ModelCatalog.tsx', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
}).outputText
  .replace('from "react"', 'from ' + JSON.stringify(reactUrl))
  .replace('import { modelsHubApi } from "../../services/modelsHubApi";', 'const modelsHubApi=globalThis.catalogApi;');
globalThis.catalogApi = {};
const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');
const load = () => import('data:text/javascript;base64,' + Buffer.from(`import React from "${reactUrl}";\n` + compiled).toString('base64'));

const hub = { machines: [{ id: 'local', name: 'Server Cora', kind: 'server', reachable: true, enabled: true, memory_bytes: 16e9,
  models: [{ name: 'qwen3:8b' }] }], roles: [], capabilities: {}, general_model: 'x' };

test('fit compares the model file with the machine memory', async () => {
  const { fit } = await load();
  assert.equal(fit(5e9, 16e9).label, 'Entra');
  assert.equal(fit(12e9, 16e9).label, 'Al limite');
  assert.equal(fit(20e9, 16e9).label, 'Troppo grande');
  assert.equal(fit(5e9, null).label, 'Memoria della macchina non nota');
});

test('catalog shows community signals, filters by tools and opens versions with fit and installed marks', async () => {
  const views = [];
  Object.assign(globalThis.catalogApi, {
    catalog: async (view) => { views.push(view); return { view, label: 'x', hidden_unfiltered: 3, errors: [], sources: 'fonti', items: [
      { id: 'ollama:qwen3', source: 'ollama', name: 'qwen3', url: 'u', rank: 6, pulls: 45700000, capabilities: ['tools', 'thinking'], sizes: ['8b'], tools: true, description: 'Qwen3' },
      { id: 'ollama:gemma3', source: 'ollama', name: 'gemma3', url: 'u', rank: 9, pulls: 1200, capabilities: ['vision'], sizes: ['4b'], tools: false, description: 'Gemma' },
    ] }; },
    ollamaTags: async () => ({ tags: [{ model: 'qwen3:8b', size_bytes: 5.2e9 }, { model: 'qwen3:235b', size_bytes: 142e9 }] }),
    downloads: async () => ({ downloads: [] }),
    startDownload: async () => ({}),
  });
  const { default: ModelCatalog } = await load();
  let view;
  await act(async () => { view = create(React.createElement(ModelCatalog, { hub, onInstalled() {} })); });
  const all = () => text(view.root);
  assert.ok(all().includes('45,7 mln download'));
  assert.ok(all().includes('3 versioni senza filtri di sicurezza nascoste'));
  const toolsOnly = view.root.findAllByType('input').find(i => i.props.type === 'checkbox');
  await act(async () => toolsOnly.props.onChange({ target: { checked: true } }));
  assert.ok(!all().includes('gemma3'));
  await act(async () => view.root.findAllByType('button').find(b => text(b) === 'Versioni e download').props.onClick());
  assert.ok(all().includes('Installato su Server Cora'));
  assert.ok(all().includes('Entra'));
  assert.ok(all().includes('Troppo grande'));
  assert.deepEqual(views, ['apprezzati']);
  await act(async () => view.unmount());
});
