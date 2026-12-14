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
const source = await readFile(new URL('../src/components/MemoryLibrary.tsx', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
}).outputText
  .replace('import AutomationRegister from "./AutomationRegister";', 'const AutomationRegister=()=>null;').replace('import ServerRegister from "./ServerRegister";', 'const ServerRegister=()=>null;')
  .replace('from "react"', 'from ' + JSON.stringify(reactUrl))
  .replace('import { ApiError, api } from "../services/api";', 'const api=globalThis.libraryApi; class ApiError extends Error {}');


const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');
const stamp = '2026-11-22T12:00:00Z';
const runId = '8598810d-8de6-4a82-8a9f-98f75bd1cbad';

test('a recorded failure can be opened and turned into a draft with its original source', async () => {
  let saved;
  globalThis.libraryApi = {
    memoryLibraryScopes: async () => ['global'],
    memoryLibrary: async () => [],
    memoryEvidenceRuns: async () => [{ id: runId, target: 'supervisor', status: 'failed', created_at: stamp }],
    memoryEvidence: async id => {
      assert.equal(id, runId);
      return {
        run_id: id,
        report: { kind: 'chat', target: 'supervisor', status: 'failed', created_at: stamp, error_type: 'TimeoutError' },
        messages: [{ id: 'message-1', role: 'user', content: 'Richiesta originale', created_at: stamp }],
        events: [],
      };
    },
    saveMemoryLibraryCard: async (document, identity) => {
      saved = { document, identity };
      return { id: 'card-1', ...identity, version: 1, document };
    },
  };
  const { default: MemoryLibrary } = await import(
    'data:text/javascript;base64,' + Buffer.from(`import React from "${reactUrl}";\n` + compiled).toString('base64')
  );
  let view;
  await act(async () => { view = create(React.createElement(MemoryLibrary)); });
  try {
    const field = name => view.root.findAllByType('label').find(node => text(node).startsWith(name));
    const change = (name, value, type = 'input') => act(async () =>
      field(name).findByType(type).props.onChange({ target: { value } }));
    const click = label => act(async () => view.root.findAllByType('button')
      .find(node => text(node) === label).props.onClick());
    const submit = label => act(async () => view.root.findAllByType('form')
      .find(form => form.findAllByType('button').some(node => text(node) === label))
      .props.onSubmit({ preventDefault() {} }));

    await change('ID esecuzione', runId);
    await submit('Apri esecuzione');
    assert.match(view.root.findAllByType('p').map(text).join('\n'), /failed · TimeoutError/, view.root.findAllByProps({role:'alert'}).map(text).join(' '));
    assert.ok(view.root.findAllByType('p').some(node => text(node) === 'Richiesta originale'));

    await click('Crea una scheda da questa fonte');
    await change('Chiave', 'collaudo');
    await change('Titolo', 'Collaudo');
    await change('Descrizione', 'Decisione da rivedere');
    await change('Contenuto', 'La prova è fallita per timeout.', 'textarea');
    await submit('Salva scheda');
    assert.equal(saved.document.state, 'draft');
    assert.deepEqual(saved.document.source_runs, [runId]);
    assert.deepEqual(saved.identity, { scope: 'global', slug: 'collaudo' });
  } finally {
    await act(async () => view.unmount());
  }
});

async function mountLibrary(overrides) {
  Object.assign(globalThis.libraryApi, overrides);
  const { default: MemoryLibrary } = await import(
    'data:text/javascript;base64,' + Buffer.from(`import React from "${reactUrl}";\n` + compiled).toString('base64')
  );
  let view;
  await act(async () => { view = create(React.createElement(MemoryLibrary)); });
  return view;
}

test('opens on the scope that holds cards instead of an empty global view', async () => {
  const asked = [];
  const view = await mountLibrary({
    memoryLibraryScopes: async () => ['serveria/serveria2'],
    memoryEvidenceRuns: async () => [],
    memoryLibrary: async scope => { asked.push(scope); return [{ id: 'c1', slug: 'c1', title: 'Scheda vera', state: 'approved', description: 'd' }]; },
  });
  assert.deepEqual(asked, ['serveria/serveria2']);
  assert.ok(text(view.root).includes('Scheda vera'));
  await act(async () => view.unmount());
});

test('a failed read is not shown as an empty library, and a broken run registry still loads cards', async () => {
  let view = await mountLibrary({
    memoryLibraryScopes: async () => ['global'],
    memoryEvidenceRuns: async () => [],
    memoryLibrary: async () => { throw new Error('db down'); },
  });
  assert.ok(text(view.root).includes('Schede non lette'));
  assert.ok(!text(view.root).includes('Nessuna scheda'));
  await act(async () => view.unmount());
  view = await mountLibrary({
    memoryLibraryScopes: async () => ['global'],
    memoryEvidenceRuns: async () => { throw new Error('runs down'); },
    memoryLibrary: async () => [{ id: 'c2', slug: 'c2', title: 'Scheda letta', state: 'approved', description: 'd' }],
  });
  assert.ok(text(view.root).includes('Scheda letta'));
  assert.ok(text(view.root).includes('registro delle esecuzioni'));
  await act(async () => view.unmount());
});

test('an empty scope says which scope and offers the others', async () => {
  const view = await mountLibrary({
    memoryLibraryScopes: async () => ['a/b', 'c/d'],
    memoryEvidenceRuns: async () => [],
    memoryLibrary: async () => [],
  });
  const all = text(view.root);
  assert.ok(all.includes("Nessuna scheda nell'ambito «a/b»"));
  assert.ok(view.root.findAllByType('button').some(node => text(node) === 'c/d'));
  await act(async () => view.unmount());
});
