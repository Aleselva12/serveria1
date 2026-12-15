import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';

const js = async (path) => ts.transpileModule(await readFile(new URL(path, import.meta.url), 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const url = (code) => 'data:text/javascript;base64,' + Buffer.from(code).toString('base64');
const guideUrl = url(await js('../src/components/automations/toolGuide.ts'));
const g = await import(guideUrl);
const m = await import(url((await js('../src/components/automations/model.ts')).replace('"./toolGuide"', JSON.stringify(guideUrl))));

const contract = (effect, required = []) => ({ id: 'x.y', effect, input_schema: { required, properties: Object.fromEntries(required.map(r => [r, { type: 'string' }])) } });
const entries = [
  { id: 'tools.py:calculator_tool', name: 'calculator_tool', description: 'Calcola', group: 'Sistema', kind: 'tool', status: 'connected', capabilities: [contract('compute', ['expression'])] },
  { id: 'tools.py:remember_tool', name: 'remember_tool', description: '', group: 'Memoria', kind: 'tool', status: 'connected', capabilities: [contract('write')] },
  { id: 'api:x', name: 'GET /x', description: '', group: 'API', kind: 'api', status: 'direct' },
  { id: 'planned:y', name: 'y', description: '', group: 'Futuro', kind: 'planned', status: 'planned' },
];

test('catalog keeps only runnable tools, with plain Italian titles and areas', () => {
  const c = m.catalogFrom(entries);
  assert.deepEqual(c.map(t => t.id), ['tools.py:calculator_tool', 'tools.py:remember_tool'], 'no API routes, no planned items; Server before Memoria');
  const calc = c[0];
  assert.equal(calc.effect, 'compute'); assert.deepEqual(calc.required, ['expression']);
  assert.equal(calc.title, 'Calcolatrice'); assert.equal(calc.area, 'Server'); assert.equal(calc.essential, true);
  assert.equal(c[1].title, 'Fai ricordare qualcosa');
});

test('unknown tools fall back to a readable technical name, never the raw function name', () => {
  assert.deepEqual(g.guideFor('programmer_git_commit'), { title: 'Programmatore: git commit', hint: 'Strumento tecnico', area: 'Strumenti tecnici' });
  assert.equal(g.guideFor('structure_owner_status').title, 'Responsabile dei piani');
  assert.equal(g.paramLabel('relative_path'), 'Percorso del file');
  assert.equal(g.paramLabel('some_new_param'), 'some new param');
});

test('canvas round trip keeps ids, config, tool and branch labels; positions stay in range', () => {
  const catalog = m.catalogFrom(entries);
  const draft = m.recipeDraft(m.RECIPES.find(r => r.id === 'calcolo'), catalog);
  assert.deepEqual(draft.missing, []);
  const canvas = m.toCanvas(draft, catalog);
  canvas.nodes[0].position = { x: -150, y: -40 };
  const back = m.fromCanvas(canvas.nodes, canvas.edges);
  assert.deepEqual(back.nodes.map(n => n.id), draft.nodes.map(n => n.id));
  assert.ok(back.nodes.every(n => n.x >= 0 && n.x <= 10000 && n.y >= 0 && n.y <= 10000));
  assert.equal(back.nodes.find(n => n.id === 'conto').tool_id, 'tools.py:calculator_tool');
  assert.deepEqual(back.nodes.find(n => n.id === 'check').config, { left: '{{conto}}', op: 'gt', right: '40' });
  assert.deepEqual(back.edges.filter(e => e.label).map(e => e.label).sort(), ['no', 'sì']);
  assert.equal(back.nodes.find(n => n.kind === 'output').tool_id, null);
});

test('recipes report tools the server does not declare instead of inventing them', () => {
  const draft = m.recipeDraft(m.RECIPES.find(r => r.id === 'salute'), []);
  assert.equal(draft.missing.length, 2);
  assert.ok(draft.nodes.filter(n => n.kind === 'tool').every(n => n.tool_id === null));
});

test('condition edges get sì first, then no, then nothing', () => {
  assert.equal(m.edgeLabelFor('condition', [], 'c'), 'sì');
  assert.equal(m.edgeLabelFor('condition', [{ source: 'c', label: 'sì' }], 'c'), 'no');
  assert.equal(m.edgeLabelFor('condition', [{ source: 'c', label: 'sì' }, { source: 'c', label: 'no' }], 'c'), undefined);
  assert.equal(m.edgeLabelFor('tool', [], 'c'), undefined);
});

test('run overlay marks running nodes and animates only the branch taken', () => {
  const run = { nodes: {
    a: { status: 'done', kind: 'trigger', label: 'A' },
    c: { status: 'done', kind: 'condition', label: 'C', outcome: 'sì', started_at: '2' },
    t: { status: 'pending', kind: 'tool', label: 'T', started_at: '3' },
  } };
  const nodes = m.overlayRun([{ id: 't', position: { x: 0, y: 0 }, data: { kind: 'tool' } }], run);
  assert.equal(nodes[0].data.status, 'running');
  const edges = m.carriedEdges([
    { id: '1', source: 'a', target: 'c' }, { id: '2', source: 'c', target: 't', label: 'sì' }, { id: '3', source: 'c', target: 'x', label: 'no' },
  ], run);
  assert.deepEqual(edges.map(e => e.className), ['flowing', 'flowing', 'muted']);
  // Nodes without a start time (never the case for the engine) go last.
  assert.deepEqual(m.traceOf(run).map(s => s.id), ['c', 't', 'a']);
});

test('schedules: sane defaults, description and next start on the chosen days', () => {
  assert.equal(m.scheduleOf({}), null);
  const s = m.scheduleOf({ schedule: { enabled: true, time: '25:99', days: [9, 0, 0, 4] } });
  assert.deepEqual(s, { enabled: true, time: '08:00', days: [0, 4], mode: 'dry_run' });
  assert.equal(m.describeSchedule(s), 'Lun, Ven alle 08:00');
  assert.equal(m.describeSchedule({ ...s, days: [0, 1, 2, 3, 4, 5, 6] }), 'Ogni giorno alle 08:00');
  const wednesday = new Date(2026, 10, 18, 9, 0); // Wed 18 Nov 2026
  const next = m.nextRun(s, wednesday);
  assert.equal(next.getDay(), 5); assert.equal(next.getHours(), 8);
  assert.equal(m.nextRun({ ...s, enabled: false }, wednesday), null);
});

test('input names are collected like the engine does', () => {
  assert.deepEqual(m.inputNames([{ data: { config: { a: '{{input.x}} e {{ input.y }}', b: { c: ['{{input.x}}', '{{nodo.campo}}'] } } } }]), ['x', 'y']);
});

test('references are explained in plain words', () => {
  assert.equal(m.explainRefs('{{input.domanda}}', {}), 'Usa il valore «domanda» che inserisci alla partenza');
  assert.equal(m.explainRefs('Riassumi {{mail}} e {{conto.items.0}}', { mail: 'Mail di oggi', conto: 'Calcolatrice' }),
    'Usa il risultato di «Mail di oggi», il risultato di «Calcolatrice» (campo items › 0)');
  assert.equal(m.explainRefs('testo semplice', {}), '');
});

test('event schedules preserve catch-up and do not display a fictitious next time', () => {
  const schedule = m.scheduleOf({schedule:{enabled:true,event:'mail.ready',catchup:60,mode:'live'}});
  assert.equal(schedule.event,'mail.ready');
  assert.equal(schedule.catchup,60);
  assert.equal(m.nextRun(schedule),null);
  assert.match(m.describeSchedule(schedule),/Riepilogo/);
});

test('practice is local, with five matching and five conflicting reminders', async () => {
  const view = await readFile(new URL('../src/components/automations/Practice.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(view,/toolsApi|fetch\(|startRun|saveDraft/);
  const rows = JSON.parse(view.split('const exercises = ')[1].split('];')[0].trim().replace(/,$/,'')+']');
  assert.equal(rows.length,10);
  assert.equal(rows.filter(row=>row.length===4).length,5);
  assert.equal(rows.filter(row=>row.length===6 && (row[2]!==row[4] || row[3]!==row[5])).length,5);
});

test('event rules preserve the source and account and display no fictitious time', () => {
  for (const event of Object.keys(m.EVENT_LABELS)) {
    const rule=m.scheduleOf({schedule:{enabled:true,event,source:'draft',account:'b',catchup:60,mode:'dry_run'}});
    assert.equal(rule.source,'draft');
    assert.equal(rule.account,'b');
    assert.equal(m.nextRun(rule),null);
    assert.ok(m.describeSchedule(rule).startsWith(m.EVENT_LABELS[event]));
  }
});

test('parallel branches keep equal titles and unique positions, no cycles or extra branches',()=>{
  const graph=m.recipeDraft(m.RECIPES.at(-1),[]);
  const canvas=m.toCanvas(graph,[]);
  const split=canvas.nodes.find(n=>n.data.kind==="condition");
  const branches=canvas.edges.filter(e=>e.source===split.id);
  assert.equal(branches.length,2);
  for(const n of canvas.nodes)n.data.label="Omonimo";
  const sorted=m.arrange(canvas.nodes,canvas.edges);
  assert.equal(new Set(sorted.map(n=>JSON.stringify(n.position))).size,canvas.nodes.length);
  assert.equal(sorted.filter(n=>n.data.label==="Omonimo").length,canvas.nodes.length);
  assert.match(m.linkIssue(sorted,canvas.edges,split.id,branches[0].target),/già/);
  const extra={...sorted.at(-1),id:"extra"};
  assert.match(m.linkIssue([...sorted,extra],canvas.edges,split.id,"extra"),/rami/);
  const before=canvas.edges.find(e=>e.target===split.id).source;
  assert.match(m.linkIssue(sorted,canvas.edges.filter(e=>e.source!==split.id),split.id,before),/ciclo/);
  assert.deepEqual(m.fromCanvas(sorted,canvas.edges).edges,graph.edges);
});

test('titles stay short and event insertion only offers available data',()=>{
  assert.ok(m.compactTitle("Parole ".repeat(120)).length<=32);
  assert.equal(m.compactTitle("Avvio"),"Avvio");
  assert.ok(m.eventFields("mail.received").some(([id])=>id==="message_id"));
  assert.ok(!m.eventFields("server.alert").some(([id])=>id==="message_id"));
  assert.deepEqual(m.eventFields("mail.ready"),[]);
});
