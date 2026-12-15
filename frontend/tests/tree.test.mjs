import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from 'typescript';
const model=readFileSync(new URL('../src/tree/model.ts',import.meta.url),'utf8');
const source=readFileSync(new URL('../src/tree/Constellation.tsx',import.meta.url),'utf8');
const snapshot=JSON.parse(readFileSync(new URL('../src/tree/cora-plan.snapshot.json',import.meta.url),'utf8'));
const projectStatus=JSON.parse(readFileSync(new URL('../src/project-status.generated.json',import.meta.url),'utf8'));
const {nodes,relations}=snapshot;
const mod=code=>'data:text/javascript;base64,'+Buffer.from(ts.transpileModule(code,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText).toString('base64');
const {severity,checks,atlasCounts}=await import(mod(model));
const first=source.indexOf('export type TreePoint');
const last=source.indexOf('type Props=');
assert.ok(first>=0&&last>first);
const {layout,trunkLayout,trunkFlows}=await import(mod(source.slice(first,last)));

test('all original nodes survive alongside T14 and the agreed memory design',()=>{
 const ids=new Set(nodes.map(n=>n.id));
 assert.equal(ids.size,nodes.length);
 assert.equal(nodes.length,592);
 assert.equal(nodes.filter(n=>n.classification==='star').length,46);
 assert.equal(nodes.filter(n=>n.classification==='planet').length,165);
 assert.equal(nodes.filter(n=>n.classification==='moon').length,366);
 assert.ok(relations.length>=37,'Baseline conceptual relations must survive');
 assert.equal(new Set(relations.map(r=>[r.from,r.to,r.kind].join('|'))).size,relations.length,'Duplicate semantic relations');
 for(const id of [...Object.keys(checks),...nodes.map(n=>n.parent).filter(Boolean),...relations.flatMap(r=>[r.from,r.to])])
   assert.ok(ids.has(id),'Missing id '+id);
 for(const id of ['immich','magazzino','worker','installare','assegnare','C1a','C1b','C1c','C1d','C1e'])
   assert.ok(ids.has(id),'Lost historical ID '+id);
});
test('V2 notes preserve actual issues, future ideas and provenance without inventing green health',()=>{
 const byId=new Map(nodes.map(n=>[n.id,n]));
 assert.ok(byId.get('T1.p1.m1').knownIssues.some(t=>t.includes('qwen3')));
 assert.ok(byId.get('F2').timeline.future.some(t=>t.includes('SQL')));
 assert.equal(byId.get('C1d').status,'idea');
 assert.equal(byId.get('C1e').status,'idea');
 for(const n of nodes.filter(n=>n.classification==='star')){
   assert.equal(n.priority,'unknown');
   assert.equal(n.timeline.present.runtimeVerified,false);
   assert.ok(Array.isArray(n.timeline.past));
   assert.ok(n.knownIssues===undefined||Array.isArray(n.knownIssues));
 }
});
test('T13 keeps historical uncertainty separate from a later confirmed device test',()=>{
 const nodesById=new Map(nodes.map(node=>[node.id,node]));
 const executor=nodesById.get('T13.p2');
 const trigger=nodesById.get('T13.p3');
 const automation=nodesById.get('T13');
 assert.equal(automation.status,'partial');
 assert.equal(automation.timeline.present.runtimeVerified,false);
 assert.ok(automation.timeline.future.some(goal=>goal.includes('push')));
 for(const node of [executor,trigger]){
   assert.equal(node.observations[0].type,'server_record');
   assert.match(node.observations[0].observedAt,/^\d{4}-\d{2}-\d{2}$/);
   assert.match(node.observations[0].commit,/^[a-f0-9]{40}$/);
 }
 assert.match(executor.observations[0].text,/inbox.+push.+indeterminato/);
 assert.match(trigger.observations[0].text,/avvio pianificato e conclusione riuscita/);
 const december=executor.observations.filter(o=>o.observedAt==='2026-12-15');
 assert.ok(december.some(o=>o.type==='server_record' && o.text.includes('16:46:52')));
 assert.ok(december.some(o=>o.type==='owner_report' && o.environment==='iPhone'));
 assert.ok(trigger.observations.some(o=>o.text.includes('16:46:22')));
 assert.equal(automation.timeline.past.at(-1).environment,'Debian di produzione');
});
test('the atlas calculates the same exact-node coverage and distinguishes the pilot cases',()=>{
 assert.deepEqual(atlasCounts(nodes,checks),{
   total:592,stars:46,planets:165,moons:366,structural:15,future:158,withoutDirectCheck:99,
 });
 const byId=new Map(nodes.map(node=>[node.id,node]));
 const counts=byId.get("T7.p2").observations.find(o=>o.type==="data_snapshot");
 const use=byId.get("T13.p2").observations.find(o=>o.type==="server_record");
 assert.match(counts.text,/Zero memorie persistenti/);
 assert.equal(counts.commit,use.commit);
 assert.ok(checks["R5.2"].includes("release_update_regression"));
 assert.equal(byId.get("T13.p4").status,"planned");
});
test('old severity helper does not propagate problems across unrelated branches',()=>{
 const a={id:'A',priority:'ok'},b={id:'B',priority:'unknown'},p={id:'p',parent:'A'},m={id:'m',parent:'p',priority:'minor'},all=[a,b,p,m];
 assert.equal(severity(a,all,new Set()),'minor');
 assert.equal(severity(a,all,new Set(['m'])),'problem');
 assert.equal(severity(b,all,new Set(['m'])),'unknown');
});
test('constellation keeps free trunk stars rather than connecting them in a fake chain',()=>{
 const {points,edges}=layout(nodes);
 assert.equal(points.length,59); // 46 stars, 6 roots, 7 branches
 assert.equal(points.filter(p=>p.kind==='star').length,46);
 const trunks=points.filter(p=>p.node.parent==='tronco');
 assert.equal(trunks.length,15);
 assert.ok(new Set(trunks.map(p=>p.x)).size>=7);
 assert.ok(new Set(trunks.map(p=>p.y)).size>=7);
 assert.ok(trunks.every(p=>p.y>350&&p.y<900));
 assert.ok(points.filter(p=>p.kind==='branch').every(p=>p.y<350));
 assert.ok(points.filter(p=>p.kind==='area').every(p=>p.y>1000));
 assert.ok(!edges.some(e=>e.kind==='child'&&e.from.startsWith('T')&&e.to.startsWith('T')));
 for(const e of edges.filter(e=>e.kind==='flow'))assert.ok(trunkFlows[e.from]?.includes(e.to));
 for(const star of nodes.filter(n=>n.classification==='star'&&n.parent!=='tronco'))
   assert.ok(edges.some(e=>e.kind==='child'&&e.from===star.parent&&e.to===star.id),'Unconnected star '+star.id);
 assert.deepEqual(trunkLayout.T6,[571,614]);
});
test('frontend V2 inspector shows structured work, live project status and evidence without duplicate test runners',()=>{
 const ui=readFileSync(new URL('../src/tree/TreeHome.tsx',import.meta.url),'utf8');
 for(const q of ['Copia schema','Presente','Problemi','Futuro','Storia','PIANETI','CONTROLLI DIRETTI','RELAZIONI','SEQUENZA OPERATIVA','api.healthDashboard()','homeRoadmap.nextWork','Stato progetto'])
   assert.ok(ui.includes(q),'Missing panel section '+q);
 assert.ok(!ui.includes('api.runTests('),'Roadmap must not trigger duplicated test execution');
 assert.ok(!ui.includes('source.nextWork'),'Current work sequence must come from project-status, not the qwe snapshot');
 assert.ok(ui.includes('knownIssues')&&ui.includes('timeline.future'));
 const evidence=readFileSync(new URL('../src/tree/roadmapEvidence.ts',import.meta.url),'utf8');
 assert.ok(ui.includes('checkState')&&ui.includes('activeRelease')&&evidence.includes('verifiedLiveE2E')&&evidence.includes('activeCommit'));
});

test('roadmap references current Home goals and shares orchestrator structural evidence',()=>{
 const goalIds=new Set(projectStatus.goals.map(g=>g.id));
 for(const node of nodes)
   for(const ref of node.roadmapRefs||[]) assert.ok(goalIds.has(ref),'Unknown roadmapRef '+node.id+' → '+ref);
 const ordered=[...projectStatus.nextWork].sort((a,b)=>a.order-b.order);
 assert.equal(new Set(ordered.map(w=>w.id)).size,ordered.length);
 assert.deepEqual(ordered.map(w=>w.id),projectStatus.nextWork.map(w=>w.id));
 // The agreed order is stable while the installed work progresses.
 assert.deepEqual(ordered.filter(w=>/^COMPLETATO/.test(w.status)).map(w=>w.id),['W3','W1']);
 assert.match(ordered.find(w=>w.id==='W2').status,/^IN COLLAUDO/);
 assert.equal(projectStatus.nextWork.find(w=>w.id==='W3').title,'Monitor automatico delle funzionalità');
 assert.deepEqual(ordered.map(w=>w.id),['W3','W1','W2']);
 assert.match(projectStatus.goals.find(g=>g.id==='ARCH-ORCHESTRATOR').state,/COMPLETATO/);
 const ui=readFileSync(new URL('../src/tree/TreeHome.tsx',import.meta.url),'utf8');
 const targets=Object.fromEntries([...ui.match(/workTargets[^=]*=\{([^}]*)\}/)[1].matchAll(/(W\d+):"([^"]+)"/g)].map(m=>[m[1],m[2]]));
 for(const w of ordered) assert.ok(nodes.some(n=>n.id===targets[w.id]),'Work item '+w.id+' must jump to an existing node');
 for(const id of ['T1','T2','T3','T4','T5','T6','T10','T11'])
   assert.ok(checks[id]?.includes('orchestrator_v1_contract'),'Missing orchestrator V1 structural evidence on '+id);
});

test('documented issues have one owner and star-level views can find descendant issues',()=>{
 const byId=new Map(nodes.map(n=>[n.id,n]));
 const issues=nodes.flatMap(n=>(n.knownIssues||[]).map(text=>({id:n.id,text})));
 assert.equal(issues.length,17,'Keep the currently open documented issues without duplicates');
 assert.equal(new Set(issues.map(x=>x.text)).size,issues.length);
 assert.equal(nodes.filter(n=>n.classification==='star'&&n.knownIssues?.length).length,2);
 for(const [id,owner] of [['C1b.m2','C1'],['R5.2.p3.m1','R5.2'],['B3.p1.m2','B3']]){
  assert.ok(byId.get(id)?.knownIssues?.length,'Missing scoped issue '+id);
  let current=byId.get(id);
  while(current&&current.id!==owner)current=byId.get(current.parent);
  assert.equal(current?.id,owner,'Issue no longer belongs to original star');
 }
 const ui=readFileSync(new URL('../src/tree/TreeHome.tsx',import.meta.url),'utf8');
 assert.ok(ui.includes('scopedIssues(n.id).length'),'Issue filter must include descendant problems');
 assert.ok(ui.includes('const issues=scopedIssues(root.id)'),'Inspector must include scoped problems');
});

test('semantic cross-node relations retain identity and do not imply independent test success',()=>{
 const allowed=new Set(['uses','depends_on','communicates_with','produces_for','verified_by','shares_evidence_with']);
 const ids=new Set(nodes.map(n=>n.id));
 for(const relation of relations){
  assert.ok(allowed.has(relation.kind),'Unexpected relation type '+relation.kind);
  assert.ok(ids.has(relation.from)&&ids.has(relation.to));
  assert.notEqual(relation.from,relation.to);
  assert.ok(relation.note);
 }
 assert.ok(relations.some(r=>r.kind==='shares_evidence_with'));
 assert.ok(relations.some(r=>r.kind==='verified_by'));
});

test('planner code review updates only the documented plan schema, not scheduling or runtime certification',()=>{
 const byId=new Map(nodes.map(n=>[n.id,n]));
 for(const id of ['T9','T9.p1','T9.p1.m1']){
  const n=byId.get(id);
  assert.equal(n.status,'partial',id+' must reflect the existing plan schema');
  assert.ok(n.observations?.some(o=>o.type==='code_review'&&o.text.includes('core/plans.py')));
 }
 for(const id of ['T9.p1.m2','T9.p2','T9.p3'])assert.equal(byId.get(id).status,'planned',id+' must not claim implemented scheduling');
 assert.equal(byId.get('T9').timeline.present.runtimeVerified,false);
});

test('V3 schema preserves canonical nodes and 18 uniquely owned legacy issues, including history',async()=>{
 const {legacyIssues,validateAtlasOverlay}=await import(mod(model));
 const issues=legacyIssues(nodes);
 assert.equal(snapshot.v3.schemaVersion,3);
 assert.equal(nodes.length,592);
 assert.equal(snapshot.v3.issues.length,18);
 assert.deepEqual(snapshot.v3.issues.filter(i=>i.state!=='resolved').map(({id,ownerNodeId,title,source})=>({id,ownerNodeId,title,source})),issues.map(({id,ownerNodeId,title,source})=>({id,ownerNodeId,title,source})));
 assert.equal(new Set(snapshot.v3.issues.map(i=>i.id)).size,18);
 assert.ok(snapshot.v3.issues.every(i=>i.source==='legacy'));
 assert.equal(snapshot.v3.migration.nodeHierarchy,'unchanged');
 assert.equal(snapshot.v3.migration.relations.startsWith('top-level'),true);
 const overlay={...snapshot.v3,relations};
 assert.deepEqual(validateAtlasOverlay(overlay,nodes),[]);
});

test('V3 issue ownership and evidence validation rejects unknown references and duplicates',async()=>{
 const {validateAtlasOverlay}=await import(mod(model));
 const overlay={schemaVersion:3,nodeResponsibilities:{},issues:[
  {id:'i',ownerNodeId:'not-a-node',title:'Example',kind:'bug',state:'open',affectedNodeIds:['also-unknown'],evidenceIds:['missing']},
  {id:'i',ownerNodeId:'A1',title:'Example again',kind:'bug',state:'open'}
 ],evidence:[],relations:[]};
 const errors=validateAtlasOverlay(overlay,nodes).join(' | ');
 for(const phrase of ['Duplicate issue','Unknown issue owner','Unknown affected node','Unknown evidence'])
  assert.ok(errors.includes(phrase),phrase);
});

test('V3 issue triage has supported categories, preserves original wording and has no invented bug verdicts',()=>{
 const allowed=new Set(['bug','integration','incomplete','missing_verification','improvement','architecture','unclassified']);
 const canonical=snapshot.v3.issues;
 assert.equal(canonical.length,18);
 assert.ok(canonical.every(i=>allowed.has(i.kind)&&i.severity==='unknown'));
 assert.deepEqual(canonical.filter(i=>i.state!=='open').map(i=>[i.id,i.state]),[['legacy:C2.p1:1','resolved']]);
 assert.equal(canonical.filter(i=>i.kind==='bug').length,0,'No bug has been established from the legacy notes alone');
 const byId=new Map(nodes.map(n=>[n.id,n]));
 for(const i of canonical.filter(i=>i.state==='open')){
  assert.ok(byId.get(i.ownerNodeId)?.knownIssues?.includes(i.title),'V2 projection diverges: '+i.id);
 }
});

test('V3 ownership review classifies all 46 stars including planned T14 and T17',()=>{
 const stars=nodes.filter(n=>n.classification==='star');
 const map=snapshot.v3.nodeResponsibilities;
 const allowed=new Set(['user_capability','internal_service','infrastructure','governance','unclassified']);
 assert.equal(stars.length,46);
 assert.deepEqual(new Set(Object.keys(map)),new Set(stars.map(n=>n.id)));
 assert.ok(Object.values(map).every(value=>allowed.has(value)));
 assert.equal(snapshot.v3.responsibilityReview.status,'proposed_with_T14_planned');
 const ids=new Set(nodes.map(n=>n.id));
 for(const item of snapshot.v3.responsibilityReview.decisions)
  for(const id of item.nodes)assert.ok(ids.has(id),'Unknown boundary review node '+id);
 assert.equal(nodes.length,592);
});

test('V3 glance projection covers each canonical star exactly once without rewriting the tree',()=>{
 const groups=snapshot.v3.atAGlanceReview.regionGroups;
 const grouped=groups.flatMap(region=>region.groups.flatMap(group=>group.starIds));
 const canonical=nodes.filter(n=>n.classification==='star').map(n=>n.id);
 assert.equal(groups.length,3);
 assert.equal(grouped.length,46);
 assert.equal(new Set(grouped).size,46,'Duplicated star in glance grouping');
 assert.deepEqual(new Set(grouped),new Set(canonical),'Missing or extra star in glance grouping');
 assert.equal(snapshot.v3.atAGlanceReview.status,'proposed');
 for(const flag of snapshot.v3.atAGlanceReview.reviewFlags)
  for(const id of flag.nodes)assert.ok(nodes.some(n=>n.id===id),'Unknown review node '+id);
});

test('V3 evolution keeps planned stars visible without promoting proposed trunk candidates',()=>{
 const view=snapshot.v3.evolutionView;
 assert.equal(view.status,'proposed_with_T14_planned');
 assert.equal(view.existingPlannedStars.length,6);
 for(const entry of view.existingPlannedStars)
  assert.equal(nodes.find(n=>n.id===entry.id)?.status,entry.status);
 assert.deepEqual(view.futureStarCandidates.map(x=>x.id),['T15','T16']);
 assert.ok(view.futureStarCandidates.every(x=>!nodes.some(n=>n.id===x.id)),'Proposed candidate prematurely promoted');
 assert.equal(nodes.find(n=>n.id==='T14')?.status,'planned');
 assert.ok(view.transitionRules.some(x=>x.includes('history')));
 assert.equal(nodes.length,592);
});

test('T14 is a planned common approval responsibility without duplicated existing nodes',()=>{
 const t14=nodes.find(n=>n.id==='T14');
 assert.equal(t14?.parent,'tronco');
 assert.equal(t14?.status,'planned');
 const approvalTree={
  T14:['T14.p1','T14.p2'],
  'T14.p1':['T14.p1.m1','T14.p1.m2','T14.p1.m3'],
  'T14.p2':['T14.p2.m1','T14.p2.m2','T14.p2.m3','T14.p2.m4'],
 };
 for(const [parent,ids] of Object.entries(approvalTree)){
  const children=nodes.filter(n=>n.parent===parent);
  assert.deepEqual(children.map(n=>n.id).sort(),ids,parent);
  for(const node of children){
   assert.equal(node.status,'planned',node.id);
   assert.ok(!checks[node.id]?.length,node.id);
  }
 }
 assert.ok(!t14.timeline.present.runtimeVerified);
 for(const id of ['R6.2','T2','T4'])
  assert.ok(nodes.some(n=>n.id===id),'Existing owner lost: '+id);
});

test('V3 compact overview exposes all regions, progressive detail and the original tree',()=>{
 const ui=readFileSync(new URL('../src/tree/Constellation.tsx',import.meta.url),'utf8');
 const css=readFileSync(new URL('../src/tree/tree.css',import.meta.url),'utf8');
 for(const expected of ['overviewMode','rm3-regions','expandedGroup','rm3-future','focusLayout(nodes,focusId)','Sintesi','Albero'])
  assert.ok(ui.includes(expected),'Missing overview feature: '+expected);
 assert.ok(css.includes('@media(max-width:650px)')&&css.includes('.rm3-summary'),'Responsive overview missing');
 const regions=snapshot.v3.atAGlanceReview.regionGroups;
 assert.deepEqual(regions.map(x=>x.region),['radici','tronco','rami']);
 const ids=regions.flatMap(r=>r.groups.flatMap(g=>g.starIds));
 assert.deepEqual(new Set(ids),new Set(nodes.filter(n=>n.classification==='star').map(n=>n.id)));
});


test('2025 recovery adds only planned objectives and no invented verification',()=>{
 const plannedIds=['T17','T7.p8.m4','T7.p7.m3','T7.p2.m3','T7.p11','T7.p12','T6.p2.m3','T9.p4','R6.2.p4','T10.p4','T11.p5','T14.p1.m3'];
 for(const id of plannedIds){const n=nodes.find(n=>n.id===id);assert.equal(n?.status,'planned',id);assert.equal(n.priority,'unknown');assert.ok(!checks[id]?.length,'Unexpected verification '+id);}
 const quality=nodes.filter(n=>n.id==='T17'||n.id.startsWith('T17.'));
 assert.equal(quality.length,11);assert.ok(quality.every(n=>n.status==='planned'));
 assert.equal(nodes.find(n=>n.id==='T17').timeline.present.runtimeVerified,false);
 assert.equal(snapshot.v3.nodeResponsibilities.T17,'internal_service');
 assert.ok(relations.some(r=>r.from==='T17'&&r.to==='T11'&&r.status==='proposed'));
 assert.ok(relations.some(r=>r.from==='T6.p2.m3'&&r.to==='T7.p8.m4'));
});


test('owner autonomy goals remain planned and separated from operational authorization',()=>{
 const ids=['T7.p13','T7.p13.m1','T7.p13.m2','T7.p5.m3','T7.p12.m3','T9.p4.m3','T13.p4','T13.p4.m1','T13.p4.m2','T13.p4.m3','T13.p4.m4','G1.p4.m3','T14.p2.m4'];
 for(const id of ids){const n=nodes.find(n=>n.id===id);assert.equal(n?.status,'planned',id);assert.equal(n.priority,'unknown');assert.ok(!checks[id]?.length,'Unexpected verification '+id);}
 for(const to of ['T9','T11','T14','T10','G1.p4.m3','T17','T7.p5'])assert.ok(relations.some(r=>r.from==='T13.p4'&&r.to===to&&r.status==='proposed'));
 assert.ok(relations.some(r=>r.from==='T7.p13'&&r.to==='R6.2'));
});
