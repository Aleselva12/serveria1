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
const source = await readFile(new URL('../src/components/modelsHub/ModelsHub.tsx', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
}).outputText
  .replace('from "react"', 'from ' + JSON.stringify(reactUrl))
  .replace('import { architectureApi } from "../../services/architectureApi";', 'const architectureApi=globalThis.hubArchitecture;')
  .replace('import { modelsHubApi } from "../../services/modelsHubApi";', 'const modelsHubApi=globalThis.hubApi;')
  .replace('import ModelSettings from "../ModelSettings";', 'const ModelSettings=()=>null;')
  .replace('import ModelCatalog from "./ModelCatalog";', 'const ModelCatalog=()=>null;')
  .replace('import ModelCompare, { pickKey } from "./ModelCompare";', 'const pickKey=(m,n)=>m+"::"+n;const ModelCompare=({keys})=>React.createElement("p",null,"CONFRONTO "+keys.join(","));')
  .replace('import ModelBenchmarks from "./ModelBenchmarks";', 'const ModelBenchmarks=()=>null;')
  .replace('import WhisperModels from "./WhisperModels";', 'const WhisperModels=()=>React.createElement("p",null,"WHISPER");')
  .replace('import "./models-hub.css";', '')
  .replace('import "./garage.css";', '')
  .replace('import Garage from "./Garage";', 'const Garage=()=>null;');
const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');

const gemma = { name: 'gemma3:4b', size: 3.4e9, running: false, declared: { capabilities: ['completion', 'vision'], context_max: 131072 },
  last_trial: { id: 't1', status: 'completed', started_at: '2026-12-04T21:00:00Z', finished_at: '2026-12-04T21:02:00Z',
    results: { italiano: { status: 'pass', detail: '' }, istruzioni: { status: 'pass', detail: '' }, json: { status: 'pass', detail: '' },
      strumenti: { status: 'unsupported', detail: 'Il modello dichiara di non supportare gli strumenti' } },
    metrics: { generation_tps: 3.6 } }, usage: { runs: 12, completed: 12, failed: 0, errors: {}, last_used: '2026-11-24T10:00:00Z' } };
const qwen = { name: 'qwen3:8b', size: 5.2e9, running: false, declared: { capabilities: ['completion', 'tools', 'thinking'], context_max: 40960 },
  last_trial: { ...gemma.last_trial, results: { ...gemma.last_trial.results, strumenti: { status: 'pass', detail: '' } } }, usage: null };
const hub = {
  general_model: 'qwen3:0.6b',
  comparison: { model: 'test', device: 'GPU test', context: 4096, at: '2026-01-01',
    cpu: { tps: 10, seconds: 2, mib: 0, tool: false }, gpu: { tps: 20, seconds: 1, mib: 512, tool: true } },
  capabilities: { italiano: 'Italiano', istruzioni: 'Istruzioni', json: 'JSON', strumenti: 'Strumenti' },
  machines: [{ id: 'local', name: 'Server Cora', kind: 'server', enabled: true, reachable: true, models: [gemma, qwen] },
             { id: 'w1', name: 'Desktop', kind: 'worker', enabled: false, reachable: false, models: [],
               detail: 'Worker spento: accendi il PC, Docker e Ollama, poi attivalo in Sistema › Macchine.' }],
  roles: [{ agent_id: 'supervisor', role: 'supervisor', label: 'Supervisor (chat)', needs_tools: true, model: 'qwen3:8b',
            machine_id: 'local', machine_name: 'Server Cora', source: 'assegnato', details: qwen, evidence: { probe: { at: '2026-01-01', tool: true } }, warnings: [] }],
};

test('the hub warns about a model without tools and asks for an explicit confirmation before saving', async () => {
  const saved = [];
  globalThis.hubApi = { hub: async () => hub, startTrial: async () => ({ run_id: 'r' }), run: async () => ({ status: 'completed' }) };
  globalThis.hubArchitecture = { save: async (...args) => { saved.push(args); return {}; } };
  const { default: ModelsHub } = await import('data:text/javascript;base64,' + Buffer.from(`import React from "${reactUrl}";\n` + compiled).toString('base64'));
  let view;
  await act(async () => { view = create(React.createElement(ModelsHub)); });
  assert.ok(text(view.root).includes('Supervisor (chat)'));
  assert.ok(text(view.root).includes('✓ Strumenti'));
  assert.ok(text(view.root).includes('Chiamata simulata corretta'));
  assert.ok(text(view.root).includes('Nessuna risposta verificabile'));
  const button = label => view.root.findAllByType('button').find(b => text(b) === label);
  await act(async () => button('Guida e benchmark').props.onClick());
  assert.ok(text(view.root).includes('512 MiB'));
  assert.ok(text(view.root).includes('Chiamata fallita'));
  await act(async () => button('In uso').props.onClick());
  await act(async () => button('Cambia').props.onClick());
  const selects = view.root.findAllByType('select');
  await act(async () => selects[1].props.onChange({ target: { value: 'gemma3:4b' } }));
  assert.ok(text(view.root).includes('Non supporta gli strumenti'));
  assert.equal(button('Usa questo modello').props.disabled, true);
  const accept = view.root.findAllByType('input').find(i => i.props.type === 'checkbox');
  await act(async () => accept.props.onChange({ target: { checked: true } }));
  assert.equal(button('Usa questo modello').props.disabled, false);
  await act(async () => button('Usa questo modello').props.onClick());
  assert.deepEqual(saved, [['supervisor', 'local', 'gemma3:4b']]);
  // Installed view: a switched-off worker says so instead of showing an empty list.
  assert.ok(!text(view.root).includes('Ha fallito la Prova Cora sugli strumenti'), 'One warning, not two, when the model declares no tools');
  await act(async () => button('Installati').props.onClick());
  assert.ok(text(view.root).includes('Worker spento'));
  assert.ok(text(view.root).includes('12 completate'));
  await act(async () => view.unmount());
});

test('ticking two installed models opens the side-by-side comparison; Trascrizione has its own tab', async () => {
  globalThis.hubApi = { hub: async () => hub };
  globalThis.hubArchitecture = { save: async () => ({}) };
  const { default: ModelsHub } = await import('data:text/javascript;base64,' + Buffer.from(`import React from "${reactUrl}";\n` + compiled + '\n//compare').toString('base64'));
  let view;
  await act(async () => { view = create(React.createElement(ModelsHub)); });
  const button = label => view.root.findAllByType('button').find(b => text(b) === label);
  await act(async () => button('Installati').props.onClick());
  const boxes = () => view.root.findAllByType('input').filter(i => i.props.type === 'checkbox');
  assert.equal(boxes().length, 2);
  await act(async () => boxes()[0].props.onChange());
  assert.ok(text(view.root).includes('1 modello scelto'));
  assert.equal(button('Confronta').props.disabled, true);
  await act(async () => boxes()[1].props.onChange());
  await act(async () => button('Confronta').props.onClick());
  assert.ok(text(view.root).includes('CONFRONTO local::gemma3:4b,local::qwen3:8b'));
  await act(async () => button('Svuota').props.onClick());
  assert.ok(!text(view.root).includes('CONFRONTO'));
  await act(async () => button('Trascrizione').props.onClick());
  assert.ok(text(view.root).includes('WHISPER'));
  await act(async () => view.unmount());
});
