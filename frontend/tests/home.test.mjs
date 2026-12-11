import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import ts from 'typescript';
import React from 'react';
import { create, act } from 'react-test-renderer';

const require = createRequire(import.meta.url);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.window = {setInterval: () => 0, clearInterval() {}};

async function compile(path, imports = {}) {
  const source = await readFile(new URL('../src/' + path, import.meta.url), 'utf8');
  const code = ts.transpileModule(source, {
    compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022, jsx: ts.JsxEmit.ReactJSX},
  }).outputText
    .replace(/import ["'][^"']+\.css["'];/g, '')
    .replace(/from ["'](react\/jsx-runtime|react|lucide-react)["']/g,
      (_, name) => 'from ' + JSON.stringify(pathToFileURL(require.resolve(name)).href))
    .replace(/from ["'](\.[^"']+)["']/g, (_, name) => 'from ' + JSON.stringify(imports[name]));
  return 'data:text/javascript;base64,' + Buffer.from(code).toString('base64');
}

const homeStatus = await compile('services/homeStatus.ts');
const homePreferences = await compile('services/homePreferences.ts');
const {DEFAULT_HOME_PREFERENCES, parseHomePreferences} = await import(homePreferences);
const links = await compile('components/home/homeLinks.ts');
const roadmap = await compile('components/ProjectRoadmap.tsx');
const stub = 'data:text/javascript,export default () => null;';
const monitorStub = 'data:text/javascript,export const useHomeMonitoring = () => globalThis.__homeMonitoring;';
const widgets = await compile('components/home/homeWidgets.tsx', {
  '../../services/homeStatus': homeStatus,
  '../PriorityAssessment': stub,
  '../ProjectRoadmap': roadmap,
  './homeLinks': links,
  './HomeAgenda': stub,
  '../../services/toolsApi': 'data:text/javascript,export const toolsApi = { schedules: async () => ({runner_active: true, schedules: []}) };',
});
const {default: Home} = await import(await compile('components/Home.tsx', {
  './CurrentCommit': stub,
  './home/homeLinks': links,
  './home/HomeSphere': stub,
  './home/homeWidgets': widgets,
  '../services/homePreferences': homePreferences,
  '../services/homeStatus': homeStatus,
  '../services/useHomeMonitoring': monitorStub,
}));

const text = renderer => JSON.stringify(renderer.toJSON());
const service = (id, label, status, browserUrl) => ({id, label, status, browserUrl, checkedAt: ''});
function resetMonitoring(overrides = {}) {
  globalThis.__homeMonitoring = {
    telemetry: null, services: [], telemetryError: '', servicesError: '', refresh() {}, ...overrides,
  };
}

async function mountHome(overrides = {}) {
  let renderer;
  await act(async () => {
    renderer = create(React.createElement(Home, {
      health: null, registry: null, checking: false, preferences: DEFAULT_HOME_PREFERENCES, onRefresh() {}, onOpenChat() {}, ...overrides,
    }));
  });
  return renderer;
}

test('Home keeps distinct entry points for updates, health, preferences and the tree', async () => {
  resetMonitoring();
  const renderer = await mountHome();
  const hrefs = renderer.root.findAllByType('a').map(a => a.props.href);
  assert.ok(hrefs.includes('#system/aggiornamenti'));
  assert.ok(hrefs.includes('#system'));
  assert.ok(hrefs.includes('#settings/personalizzazione'));
  assert.ok(hrefs.includes('#homepage-schema-albero'));
  await act(async () => renderer.unmount());
});

test('Home without a backend preserves unknown services and absent measurements', async () => {
  resetMonitoring();
  const renderer = await mountHome();
  const states = renderer.root.findAllByProps({className: 'home-v2-service-state'});
  assert.equal(states.length, 2);
  assert.ok(states.every(state => state.children.join('') === 'Non verificato'));
  assert.ok(renderer.root.findAllByType('dd').every(node => node.children.join('') === '—'));
  await act(async () => renderer.unmount());
});

test('Home uses real measurements, avoids duplicate services and refreshes both sources', async () => {
  let refreshes = 0, backendRefreshes = 0;
  resetMonitoring({
    telemetry: {
      cpu: {percent: 42, temperatureC: 53.5},
      ram: {percent: 10},
      gpu: {percent: 0, temperatureC: 41, label: 'Tesla P40'},
      disks: [],
    },
    services: [service('fastapi', 'FastAPI', 'ready'), service('ollama', 'Ollama', 'offline'),
      service('immich', 'Immich', 'unknown')],
    refresh: () => refreshes++,
  });
  const renderer = await mountHome({health: {ollama_online: false}, onRefresh: () => backendRefreshes++});
  assert.equal(renderer.root.findAllByProps({className: 'home-v2-service-state'}).length, 3);
  assert.match(text(renderer), /1\/3 servizi raggiungibili/);
  assert.match(text(renderer), /1 non verificati/);
  assert.match(text(renderer), /42%/);
  const gpuProgress = renderer.root.findByProps({ 'aria-label': 'GPU', value: 0 });
  assert.equal(gpuProgress.type, 'progress');
  const temperatures = renderer.root.findByProps({'aria-labelledby': 'home-temperatures-title'});
  assert.deepEqual(temperatures.findAllByType('dd').map(node => node.children.join('')), ['53,5 °C', '41 °C']);
  assert.equal(temperatures.findByType('small').children.join(''), 'Tesla P40');
  await act(async () => renderer.root.findByProps({'aria-label': 'Aggiorna stato del server'}).props.onClick());
  assert.equal(refreshes, 1);
  assert.equal(backendRefreshes, 1);
  await act(async () => renderer.unmount());
});

test('Home follows saved order and visibility while handling stale IDs and unavailable links', async () => {
  resetMonitoring({
    services: [
      service('immich', 'Immich', 'ready', 'https://foto.example/'),
      service('clienti', 'Clienti', 'ready', 'https://clienti.example/'),
      service('preventivi', 'Preventivi', 'offline', 'https://preventivi.example/'),
      service('controllo_ordini', 'Controllo Ordini', 'unknown', 'javascript:alert(1)'),
      service('magazzino_tele', 'Magazzino Tele', 'ready', 'https://tele.example/'),
      service('ollama', 'Ollama', 'ready', 'https://ollama.example/'),
    ],
  });
  const renderer = await mountHome({
    preferences: parseHomePreferences(JSON.stringify({
      links: {order: ['retired', 'files', 'files', 'magazzino-tele'], hidden: ['chat', 'clienti', 12]},
      widgets: {order: ['priorities', 'server', 'roadmap'], hidden: ['roadmap']},
    })),
  });
  const shortcuts = renderer.root.findAllByProps({className: 'home-v2-links'})[0];
  const anchors = shortcuts.findAllByType('a');
  assert.deepEqual(anchors.map(a => a.props.href), ['https://tele.example/', 'https://preventivi.example/']);
  assert.ok(anchors.every(a => a.props.target === '_blank' && a.props.rel === 'noopener noreferrer'));
  const unavailable = shortcuts.findByProps({className: 'home-v2-link-unavailable'});
  assert.match(JSON.stringify(unavailable.findByType('strong').children), /Controllo Ordini/);
  const satellites = renderer.root.findAllByProps({className: 'home-satellite'});
  assert.deepEqual(satellites.slice(0, 2).map(a => a.props.href), ['#files', '#calendar']);
  assert.equal(renderer.root.findAllByProps({href: '#homepage-schema-albero'}).length, 0);
  assert.equal(renderer.root.findAllByProps({'aria-label': 'Apri Chat'}).length, 0);
  assert.deepEqual(parseHomePreferences('invalid'), DEFAULT_HOME_PREFERENCES);
  await act(async () => renderer.unmount());
});

test('service lookup failure is never summarized as all services operational', async () => {
  const status = await import(homeStatus);
  assert.equal(status.serviceSummary([], 'offline'), 'Stato dei servizi non disponibile');
  assert.equal(status.serviceStatusLabels.unknown, 'Non verificato');
});

test('manual monitoring refresh refetches both sources, clears failed metrics and stops after unmount', async () => {
  let metricCalls = 0, serviceCalls = 0, fail = false;
  globalThis.window = {setInterval: () => 0};
  globalThis.__monitorApi = {
    telemetry: async () => { metricCalls++; if (fail) throw Error('Metrics unavailable'); return {sampledAt: 'test'}; },
    services: async () => { serviceCalls++; return {services: [{id: 'api', status: 'ready'}]}; },
  };
  const {useHomeMonitoring} = await import(await compile('services/useHomeMonitoring.ts', {
    './api': 'data:text/javascript,export const api = globalThis.__monitorApi;',
  }));
  let state, renderer;
  function Driver() { state = useHomeMonitoring(); return null; }
  await act(async () => { renderer = create(React.createElement(Driver)); });
  assert.equal(metricCalls, 1);
  assert.equal(serviceCalls, 1);
  fail = true;
  await act(async () => state.refresh());
  assert.equal(metricCalls, 2);
  assert.equal(serviceCalls, 2);
  assert.equal(state.telemetry, null);
  assert.equal(state.services.length, 1);
  assert.equal(state.telemetryError, 'Metrics unavailable');
  const refresh = state.refresh;
  await act(async () => renderer.unmount());
  refresh();
  assert.equal(metricCalls, 2);
  assert.equal(serviceCalls, 2);
});
