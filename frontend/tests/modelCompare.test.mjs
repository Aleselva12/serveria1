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
const compile = async (file, replacements) => {
  let out = ts.transpileModule(await readFile(new URL('../src/components/modelsHub/' + file, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
  }).outputText.replace('from "react"', 'from ' + JSON.stringify(reactUrl));
  for (const [a, b] of replacements) out = out.replace(a, b);
  return import('data:text/javascript;base64,' + Buffer.from(`import React from "${reactUrl}";\n` + out).toString('base64'));
};
const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');

const trial = (tools, tps) => ({ id: 't', status: 'completed', started_at: '2026-12-04T21:00:00Z', finished_at: '2026-12-04T21:02:00Z',
  results: { italiano: { status: 'pass', detail: '' }, strumenti: { status: tools, detail: '' } }, metrics: { generation_tps: tps, load_s: 4 } });
const gemma = { name: 'gemma3:4b', size: 3.4e9, declared: { capabilities: ['completion', 'vision'], context_max: 131072 }, last_trial: trial('unsupported', 3.6), usage: null };
const qwen = { name: 'qwen3:8b', size: 5.2e9, declared: { capabilities: ['completion', 'tools', 'thinking'], context_max: 40960 }, last_trial: trial('pass', 1.7),
  usage: { runs: 3, completed: 2, failed: 1, errors: {}, last_used: null } };
const hub = { general_model: 'x', capabilities: { italiano: 'Italiano', strumenti: 'Strumenti' },
  machines: [{ id: 'local', name: 'Server Cora', kind: 'server', enabled: true, reachable: true, memory_bytes: 16e9, models: [gemma, qwen] }],
  roles: [{ agent_id: 'supervisor', label: 'Supervisor (chat)', machine_id: 'local', model: 'qwen3:8b' }] };

test('comparison lines models up by capability, trial, speed and who uses them', async () => {
  const { default: ModelCompare, pickedModels } = await compile('ModelCompare.tsx', [
    ['import { fit } from "./ModelCatalog";', 'const fit=(s,m)=>({label:s<=m*0.6?"Entra":"Al limite",cls:"yes"});']]);
  assert.equal(pickedModels(hub, ['local::qwen3:8b', 'w1::gone', 'local::gemma3:4b']).length, 2);
  const removed = [];
  let view;
  await act(async () => { view = create(React.createElement(ModelCompare, { hub, keys: ['local::gemma3:4b', 'local::qwen3:8b'], onRemove: k => removed.push(k), onClose: () => {} })); });
  const rows = Object.fromEntries(view.root.findAllByType('tr').slice(1).map(tr => [text(tr.findByType('th')), tr.findAllByType('td').map(text)]));
  assert.deepEqual(rows['Strumenti (dichiarato)'], ['✗', '✓']);
  assert.deepEqual(rows['Prova Cora: Strumenti'], ['✗', '✓']);
  assert.deepEqual(rows['Velocità di scrittura'], ['3.6 token/s', '1.7 token/s']);
  assert.equal(view.root.findAllByProps({ className: 'mh-best' }).length, 1);
  assert.deepEqual(rows['Usato ora da'], ['Nessun agente', 'Supervisor (chat)']);
  assert.deepEqual(rows['Uso in Cora'], ['Mai usato', '2 completate, 1 fallite']);
  await act(async () => view.root.findAllByType('button').find(b => text(b) === 'Togli').props.onClick());
  assert.deepEqual(removed, ['local::gemma3:4b']);
  await act(async () => view.unmount());
});

test('Trascrizione: download, then an explicit choice; the active model is marked', async () => {
  const calls = [];
  let state = { note: 'Solo sul server.', loaded: null, active_path: '/state/models/whisper', download: null, models: [
    { model: 'small', label: 'Small', disk_mb: 484, ram_gb: 1.2, hour_minutes: 60, quality: 'Discreta', measured: true, installed: true, active: true, path: '/state/models/whisper', size_bytes: 1 },
    { model: 'medium', label: 'Medium', disk_mb: 1530, ram_gb: 2.5, hour_minutes: 150, quality: 'Buona', measured: false, installed: false, active: false, path: null, size_bytes: null },
    { model: 'large-v3', label: 'Large v3', disk_mb: 3090, ram_gb: 12, hour_minutes: 300, quality: 'Migliore', measured: false, installed: true, active: false, path: '/x', size_bytes: 1 }] };
  globalThis.whisperApi = { whisper: async () => state,
    whisperDownload: async m => { calls.push(['download', m]); },
    whisperActivate: async m => { calls.push(['activate', m]); return { note: 'Attivo dalla prossima trascrizione.' }; } };
  const { default: WhisperModels, hours } = await compile('WhisperModels.tsx', [
    ['import { modelsHubApi } from "../../services/modelsHubApi";', 'const modelsHubApi=globalThis.whisperApi;']]);
  assert.equal(hours(60), 'circa 1 ora');
  assert.equal(hours(150), 'circa 2,5 ore');
  let view;
  await act(async () => { view = create(React.createElement(WhisperModels, { memoryBytes: 16e9 })); });
  const all = text(view.root);
  assert.ok(all.includes('Attivo') && all.includes('(misurato)') && all.includes('(stima)'));
  assert.ok(all.includes('Occupa molta della memoria'), 'large model warns about memory');
  const button = label => view.root.findAllByType('button').find(b => text(b) === label);
  await act(async () => button('Scarica sul server').props.onClick());
  assert.ok(text(view.root).includes('non diventa attivo da solo'));
  await act(async () => button('Usa per le trascrizioni').props.onClick());
  assert.deepEqual(calls, [['download', 'medium'], ['activate', 'large-v3']]);
  await act(async () => view.unmount());
});
