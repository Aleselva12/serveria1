export type Node = {
  id:string;title:string;parent?:string;role?:string;classification?:string;
  status?:string;priority?:string;note?:string;earlierNote?:string;trunkLinks?:string[];
  code?:string;knownIssues?:string[];roadmapRefs?:string[];
  observations?:Array<{text:string;type?:string;commit?:string|null;observedAt?:string|null;environment?:string}>;
  timeline?:{past?:Array<string|{text?:string;commit?:string;at?:string;environment?:string}>;present?:{statement?:string;source?:string;runtimeVerified?:boolean};future?:string[]};
};
export const isWithoutDirectCheck=(node:Node,mapping:Readonly<Record<string,readonly string[]>>)=>
  (node.status==="present"||node.status==="partial")&&!mapping[node.id]?.length;

export function atlasCounts(nodes:readonly Node[],mapping:Readonly<Record<string,readonly string[]>>){
  const counts={total:nodes.length,stars:0,planets:0,moons:0,structural:0,future:0,withoutDirectCheck:0};
  for(const node of nodes){
    if(node.classification==="star")counts.stars++;
    else if(node.classification==="planet")counts.planets++;
    else if(node.classification==="moon")counts.moons++;
    else counts.structural++;
    if(node.status==="planned"||node.status==="idea")counts.future++;
    if(isWithoutDirectCheck(node,mapping))counts.withoutDirectCheck++;
  }
  return counts;
}
export const rank=["unknown","ok","plan","minor","problem"];
/** Historical primitive retained for old coverage; run evidence and status use distinct helpers in TreeHome. */
export function severity(n:Node,nodes:Node[],failures:Set<string>):string {
  const own=failures.has(n.id)?"problem":n.priority||"unknown";
  return nodes.filter(c=>c.parent===n.id).reduce((state,c)=>{
    const child=severity(c,nodes,failures);
    return rank.indexOf(child)>=3&&rank.indexOf(child)>rank.indexOf(state)?child:state;
  },own);
}
/** References only the pre-existing shared health catalog; never runs checks from the map. */
export const checks:Record<string,string[]>={
  "T7.p1":["memory_owner_regression"],"T7.p1.m1":["memory_owner_regression"],"T7.p1.m2":["memory_owner_regression"],
  "T7.p2":["memory_semantic_regression","memory_e2e"],"T7.p2.m1":["memory_semantic_regression","memory_e2e"],"T7.p2.m2":["memory_semantic_regression"],
  "T7.p3":["memory_episodes_regression"],"T7.p3.m1":["memory_episodes_regression"],"T7.p3.m2":["memory_evidence_regression"],
  "T7.p4":["memory_working_regression"],"T7.p4.m1":["memory_working_regression"],"T7.p4.m2":["memory_working_regression"],
  "T7.p6":["memory_evidence_regression"],"T7.p6.m1":["memory_evidence_regression"],"T7.p6.m2":["memory_evidence_regression"],
  "T7.p7":["memory_evidence_regression"],"T7.p7.m1":["memory_evidence_regression"],"T7.p7.m2":["memory_evidence_regression"],
  "T7.p5":["memory_library_e2e"],"T7.p8":["memory_library_e2e"],"T7.p8.m1":["memory_library_e2e"],
  "T7.p9":["memory_library_e2e"],"T7.p9.m1":["memory_library_e2e"],"T7.p9.m2":["memory_library_e2e"],
  "T7.p10":["memory_library_e2e"],"T7.p10.m1":["memory_library_e2e"],"T7.p10.m2":["memory_library_e2e"],
  "R4.1":["debian_host_e2e","systemd_host_e2e","host_admin_e2e"],
  "R4.1.p1":["host_ops_regression","debian_host_e2e"],"R4.1.p1.m1":["debian_host_e2e"],"R4.1.p1.m2":["debian_host_e2e"],
  "R4.1.p2":["host_ops_regression","systemd_host_e2e"],"R4.1.p2.m1":["systemd_host_e2e"],"R4.1.p2.m2":["systemd_host_e2e"],
  "R4.1.p3":["host_ops_regression","host_admin_e2e"],"R4.1.p3.m1":["host_admin_e2e","terminal_e2e"],"R4.1.p3.m2":["host_admin_e2e"],
  "T11.p4":["verification_runner_regression","evidence_provenance_regression"],
  "T11.p3.m2":["evidence_provenance_regression"],
  "T11.p3.m1":["evidence_provenance_regression"],
  "T11.p3":["evidence_provenance_regression"],
  "assegnare.m2":["worker_e2e"],
  "C1.p6.m1":["calendar_e2e"],
  "C3.p4.m1":["word_document_regression","word_live_e2e"],
  "C2.p1":["gmail_read_e2e"],"C2.p1.m1":["gmail_read_e2e"],"C2.p1.m2":["gmail_read_e2e"],
  "B1.p3.m1":["files_live_e2e"],
  "B3.p2.m2":["preventivi_e2e"],
  "B3.p2.m1":["preventivi_e2e"],
  "B3.p2":["preventivi_e2e"],
  "A1.p2.m2":["chat_e2e"],
  "A1.p2":["chat_tools_regression","chat_e2e"],
  "T11.p4.m2":["audio_e2e", "calendar_regression", "agent_bindings_regression"],
  "T11.p4.m1":["chat_e2e"],
  "T2.p3.m1":["chat_e2e"],
  "R5.2.p1.m2":["updates_rollback"],
  "R5.2.p1.m1":["updates_rollback"],
  "R5.2.p1":["release_update_regression","updates_rollback"],
  "R3.1.p1.m1":["ollama"],
  "R2.2.p2.m2":["files_regression"],
  "R2.2.p1.m2":["library_copy_regression"],
  "R2.1.p1":["database"],
  "R2.1.p3.m1":["migration_contract_regression"],
  "G1.p1.m2":["programmer_graph_regression"],
  "G1.p1.m1":["programmer_graph_regression"],
  "G1.p1":["programmer_graph_regression"],
  "G1.p3.m2":["programmer_workspace_regression"],
  "G1.p3.m1":["programmer_workspace_regression"],
  "G1.p3":["programmer_workspace_regression"],
  "G1.p2.m1":["programmer_workspace_regression"],
  "C3.p2.m1":["audio_engine_regression"],
  "R3.1.p2.m1":["audio_engine_regression"],
  "A2.p3.m1":["adaptive_context_regression"],
  "T6.p2.m2":["adaptive_context_regression"],
  "T6.p2.m1":["supervisor_recall_regression","adaptive_context_regression"],
  "T6.p2":["adaptive_context_regression"],
  "T12.p4.m2":["provider_diagnostics_regression"],
  "T10.p2.m1":["provider_diagnostics_regression"],
  "T10.p2":["provider_diagnostics_regression"],
  "assegnare.m1":["model_selection_regression"],
  "worker.p3.m2":["machine_registry_regression"],
  "R1.3.p2.m1":["machine_registry_regression"],
  "R1.2.p2.m1":["machine_registry_regression"],
  "installare.m2":["machine_registry_regression"],
  "installare.m1":["machine_registry_regression"],
  "worker.p3":["model_profile_regression"],
  "R1.3.p1.m2":["model_profile_regression"],
  "R3.2.p1.m1":["model_profile_regression"],
  "R3.2.p1":["models_config_regression","model_profile_regression"],
  "T1.p3.m2":["larva_observer_regression"],
  "T1.p3.m1":["larva_observer_regression"],
  "T1.p3":["larva_observer_regression"],
  "T1.p2.m1":["shadow_route_regression"],
  "T1.p2":["shadow_route_regression"],
  "T13.p1":["automation_language_regression","automation_draft_regression"],
  "T13.p1.m2":["automation_language_regression","automation_draft_regression"],
  "T2.p2":["capability_permissions_regression"],
  "T2.p2.m1":["capability_permissions_regression"],
  "T2.p2.m2":["capability_permissions_regression"],
  "R6.2.p1":["capability_permissions_regression"],
  "R6.2.p1.m1":["capability_permissions_regression"],
  "R6.2.p1.m2":["capability_permissions_regression"],
  "R6.2.p2.m1":["capability_permissions_regression"],
  "T13.p2.m1":["capability_permissions_regression"],
  "T3.p1":["coordinator_regression"],
  "T3.p1.m1":["coordinator_regression"],
  "T3.p1.m2":["coordinator_regression"],
  "T3.p2":["coordinator_regression"],
  "T3.p2.m1":["coordinator_regression"],
  "T4.p2":["runtime_state_regression"],
  "T4.p2.m1":["runtime_state_regression"],
  "T4.p2.m2":["runtime_state_regression"],
  "T5.p1":["runtime_state_regression"],
  "T5.p1.m1":["runtime_state_regression"],
  "T13.p2.m2":["runtime_state_regression","atlas_automation_execution_regression"],
  "T5.p2":["component_protocol_regression"],
  "T5.p2.m1":["component_protocol_regression"],
  "T5.p2.m2":["component_protocol_regression"],
  "T6.p3":["context_packet_regression"],
  "T6.p3.m1":["context_packet_regression"],
  "T6.p3.m2":["context_packet_regression"],
  "T8.p2":["agent_bindings_regression"],
  "T8.p2.m1":["agent_bindings_regression"],
  "T8.p2.m2":["agent_bindings_regression"],
  "T10.p3.m1":["diagnostic_trace_regression"],
  "T5.p1.m2":["diagnostic_trace_regression"],
  "R6.1.p2":["security_audit_regression","auth_guard_regression"],
  "R6.1.p2.m1":["auth_guard_regression"],
  "R6.1.p2.m2":["auth_guard_regression"],
  "R6.1.p1":["tailscale_identity_regression"],
  "R6.1.p1.m1":["tailscale_identity_regression"],
  "B2.p1":["library_files_regression","library_copy_regression"],
  "B2.p1.m1":["library_copy_regression"],
  "B2.p3":["library_edit_regression"],
  "B2.p3.m1":["library_edit_regression", "library_monitor_regression"],
  "B2.p3.m2":["library_edit_regression"],
  "B3.p4":["library_edit_regression"],
  "B3.p4.m2":["library_edit_regression"],
  "B2.p2":["library_files_regression","library_search_regression"],
  "B2.p2.m1":["library_search_regression"],
  "B1.p1.m2":["file_preview_regression"],
  "C1c":["push_payload_regression"],
  "T2.p1":["tool_registry_regression"],
  "T2.p1.m1":["tool_registry_regression"],
  "T2.p1.m2":["tool_registry_regression"],
  "T8.p1":["tool_registry_regression"],
  "T8.p1.m1":["tool_registry_regression"],
  "T8.p1.m2":["tool_registry_regression"],
  "T11.p1":["health_registry_regression", "test_inventory_regression"],
  "T11.p1.m1":["health_registry_regression", "test_inventory_regression"],
  "T11.p1.m2":["health_registry_regression", "test_inventory_regression"],
  "T11.p2":["verification_runner_regression","health_registry_regression", "test_inventory_regression"],
  "T11.p2.m1":["health_registry_regression", "test_inventory_regression"],
  "T11.p2.m2":["health_registry_regression", "test_inventory_regression"],

  "B1.p1":["library_files_regression","files_browse_regression"],
  "B1.p1.m1":["files_browse_regression"],
  "B1.p2":["library_files_regression","files_e2e", "files_lifecycle_regression", "files_access_regression","files_live_e2e"],
  "B3.p1":["documents_regression","word_document_regression","word_live_e2e"],
  "B3.p1.m1":["word_document_regression"],
  "B3.p1.m2":["word_document_regression","word_live_e2e"],
  "B3.p4.m1":["word_document_regression"],
  "C2.p2.m2":["gmail_e2e"],
  "D4.p2":["preventivi_e2e"],
  "D4.p2.m1":["preventivi_e2e"],
  "D4.p2.m2":["preventivi_e2e"],

  "R1.2.p2":["desktop_e2e"],"R1.2.p2.m2":["desktop_e2e"],"R1.2.p3.m1":["desktop_e2e"],
  "R1.3.p2":["laptop_e2e"],
  "T1.p1":["chat_contract","chat_e2e"],"T1.p1.m2":["chat_e2e"],
  "T6.p1":["chat_context_regression","memory_regression"],"T6.p1.m1":["memory_regression"],"T6.p1.m2":["prompt_budget_regression","memory_regression"],
  "T8.p3":["models_config_regression","worker_e2e"],"T8.p3.m1":["worker_e2e"],"T8.p3.m2":["worker_e2e"],
  "B1.p2.m1":["files_e2e","files_live_e2e"],"B1.p2.m2":["files_regression","files_live_e2e"],"B1.p3.m2":["files_regression"],
  "C1b.m1":["calendar_regression"],"C1b.m2":["calendar_regression"],
  "R1.2":["worker_contract","desktop_e2e"],"R1.3":["worker_contract","laptop_e2e"],
  "R2.1":["database"],"B2":["library"],"C3":["audio","audio_word_contract","audio_e2e"],
  "B3":["word_sample"],"R3.1":["ollama"],
  "A1":["chat_contract","chat_e2e"],"T1":["chat_contract","orchestrator_v1_contract","orchestration_regression","chat_e2e"],
  "T2":["orchestrator_v1_contract"],"T3":["orchestrator_v1_contract"],"T4":["orchestrator_v1_contract"],
  "T5":["orchestrator_v1_contract"],"T6":["orchestrator_v1_contract"],
  "T10":["orchestrator_v1_contract","chat_e2e"],"T11":["orchestrator_v1_contract","chat_contract","audio_word_contract"],
  "C1":["calendar_contract","calendar_regression","calendar_e2e"],"C1a":["calendar_contract"],"C1b":["calendar_auth_regression","calendar_e2e"],
  "C2":["gmail_read_e2e","gmail_contract","gmail_e2e"],
  "worker":["worker_contract","worker_e2e"],"T8":["worker_contract","worker_e2e"],
  "installare":["worker_contract"],"assegnare":["worker_chat_regression","worker_e2e"],
  "T7":["memory_regression","memory_e2e","memory_owner_regression","memory_semantic_regression","memory_episodes_regression","memory_working_regression"],"B1":["files_regression","files_e2e"],"C3.p4":["audio_e2e","word_live_e2e"],
  "immich":["immich_e2e"],"magazzino":["magazzino_e2e"],
  "R1.1.p3.m2":["terminal_e2e"],
  "D4":["preventivi_e2e"],"R5.1":["backup_restore","data_backup_e2e"],"R5.2":["release_update_regression","updates_rollback"],
  "R5.2.p2":["dependency_audit","release_update_regression"],"R4.2.p2":["dependency_audit","backend_lifecycle_regression"],"R5.1.p1":["backup_regression"],"R5.2.p3":["managed_apps_regression"],"T2.p3":["chat_tools_regression"],"A1.p1":["chat_context_regression"],"A2.p1":["conversation_history_regression"],"A2.p2":["conversation_history_regression"],"C2.p4":["documents_regression"],"C1.p6":["calendar_auth_regression"],"C3.p1":["audio_ui_regression"],"R3.1.p1":["server_sampling_regression","models_config_regression"],"G1.p2":["programmer_agent_regression"],"T12.p2":["architecture_regression"],"T10.p1":["architecture_regression"],"R6.2.p2":["security_audit_regression"],"T12.p1":["roadmap_priority_regression"],
  // Direct, bounded checks added in the Atlas coverage review.
  "R1.1.p1.m1":["atlas_host_telemetry_regression"],
  "R2.1.p1.m2":["diagnostic_trace_regression"],
  "R3.2":["models_config_regression"],
  "B2.p1.m2":["library_monitor_regression"],
  "B2.p2.m2":["library_search_regression"],
  "R6.2":["capability_permissions_regression"],
  "R6.2.p3.m1":["capability_permissions_regression"],
  "T7.p9.m3":["memory_library_e2e"],
  "A1.p3.m2":["runtime_state_regression"],
  "T12.p2.m1":["agent_bindings_regression"],
  "R5.2.p2.m1":["release_update_regression"],
  "D4.p1":["preventivi_e2e"],
  "R1.1.p2":["atlas_host_telemetry_regression"],
  "R1.1.p2.m1":["atlas_host_telemetry_regression"],
  "R2.2":["atlas_host_telemetry_regression"],
  "R2.2.p1":["atlas_host_telemetry_regression"],
  "R2.2.p1.m1":["atlas_host_telemetry_regression"],
  "R2.2.p2.m1":["atlas_host_telemetry_regression"],
  "R4.2":["atlas_deployment_contract_regression"],
  "R4.2.p1":["atlas_deployment_contract_regression"],
  "R4.2.p1.m1":["atlas_deployment_contract_regression"],
  "R4.2.p1.m2":["atlas_deployment_contract_regression"],
  "R4.2.p2.m1":["atlas_deployment_contract_regression"],
  "R4.2.p2.m2":["atlas_deployment_contract_regression"],
  "R4.2.p3":["atlas_frontend_artifacts_regression"],
  "R4.2.p3.m1":["atlas_frontend_artifacts_regression"],
  "T12.p3":["atlas_frontend_artifacts_regression"],
  "R5.1.p1.m1":["atlas_backup_contract_regression"],
  "R5.1.p1.m2":["atlas_backup_contract_regression"],
  "R5.1.p2":["atlas_backup_contract_regression"],
  "R5.1.p2.m1":["atlas_backup_contract_regression"],
  "R5.1.p2.m2":["atlas_backup_contract_regression"],
  "R5.2.p3.m2":["atlas_managed_app_regression"],
  "magazzino.p3":["atlas_managed_app_regression"],
  "magazzino.p3.m1":["atlas_managed_app_regression"],
  "T3.p2.m2":["atlas_service_status_regression"],
  "magazzino.p3.m2":["atlas_service_status_regression"],
  "R2.1.p1.m1":["atlas_runtime_admission_regression"],
  "T4.p1":["atlas_runtime_admission_regression"],
  "T4.p1.m1":["atlas_runtime_admission_regression"],
  "T4.p1.m2":["atlas_runtime_admission_regression"],
  "T1.p1.m1":["atlas_chat_route_regression"],
  "T10.p1.m1":["atlas_chat_route_regression"],
  "T10.p1.m2":["atlas_chat_route_regression"],
  "T12.p4":["atlas_chat_route_regression"],
  "T12.p4.m1":["atlas_chat_route_regression"],
  "A1.p1.m1":["atlas_chat_route_regression"],
  "A1.p1.m2":["atlas_chat_route_regression"],
  "A1.p1.m3":["atlas_chat_route_regression"],
  "A1.p3":["atlas_chat_route_regression"],
  "A1.p3.m1":["atlas_chat_route_regression"],
  "A1.p2.m1":["atlas_chat_input_regression"],
  "A2":["atlas_conversation_routes_regression"],
  "A2.p1.m1":["atlas_conversation_routes_regression"],
  "A2.p1.m2":["atlas_conversation_routes_regression"],
  "A2.p2.m2":["atlas_conversation_routes_regression"],
  "T9":["atlas_plan_contract_regression"],
  "T9.p1":["atlas_plan_contract_regression"],
  "T9.p1.m1":["atlas_plan_contract_regression"],
  "T13":["atlas_automation_execution_regression"],
  "T13.p2":["automation_output_regression","atlas_automation_execution_regression"],
  "T13.p3":["automation_recovery_regression","automation_events_regression","atlas_automation_execution_regression"],
  "T13.p3.m1":["automation_recovery_regression","atlas_automation_execution_regression"],
  "T13.p3.m2":["automation_events_regression","atlas_automation_execution_regression"],
  "C1a.m2":["atlas_calendar_dates_regression"],
  "C1.p6.m2":["atlas_calendar_dates_regression"],
  "C2.p2":["atlas_mail_digest_regression"],
  "C2.p2.m1":["atlas_mail_digest_regression"],
  "R3.1.p2":["atlas_audio_diarization_regression"],
  "R3.1.p2.m2":["atlas_audio_diarization_regression"],
  "C3.p2":["atlas_audio_diarization_regression"],
  "C3.p2.m2":["atlas_audio_diarization_regression"],
  "worker.p4.m2":["atlas_worker_fallback_regression"],
  "T10.p2.m2":["atlas_worker_fallback_regression"],
  "R3.1.p3":["atlas_embedding_contract_regression"],
  "R3.1.p3.m1":["atlas_embedding_contract_regression"],
  "T12.p1.m1":["atlas_roadmap_catalog_regression"],
  "T12.p1.m2":["atlas_roadmap_catalog_regression"],
  "D5.p2":["atlas_roadmap_catalog_regression"],
  "D5.p2.m1":["atlas_roadmap_catalog_regression"],
  "D5.p4":["atlas_roadmap_catalog_regression"],
  "D5.p4.m1":["atlas_roadmap_catalog_regression"],
  "D5.p4.m2":["atlas_roadmap_catalog_regression"],
  "C2.p4.m2":["preventivi_e2e"],
  "G1":["atlas_programmer_release_regression"],
  "G1.p2.m2":["atlas_programmer_release_regression"],
  "T7.p8.m2":["atlas_memory_validity_regression"],
};

/**
 * Atlas V3 semantic model. These records describe architecture and work; they
 * are not runtime health verdicts. The V2 node hierarchy remains authoritative.
 */
export type AtlasNodeKind = "star" | "planet" | "moon" | "area" | "branch" | "trunk" | "roots";
export type AtlasResponsibilityKind = "user_capability" | "internal_service" | "infrastructure" | "governance" | "unclassified";
export type AtlasIssueKind = "bug" | "integration" | "incomplete" | "missing_verification" | "improvement" | "architecture" | "unclassified";
export type AtlasIssueState = "open" | "in_progress" | "resolved" | "needs_verification";
export type AtlasEvidenceKind = "code_review" | "ci_test" | "debian_test" | "manual_observation" | "unknown";
export type AtlasRelationKind = "uses" | "depends_on" | "communicates_with" | "produces_for" | "verified_by" | "shares_evidence_with";
export type AtlasEvidence = {
  id:string;kind:AtlasEvidenceKind;nodeId:string;description:string;
  commit?:string;observedAt?:string;checkId?:string;scope?:string;result?:"pass"|"fail"|"unknown";
};
export type AtlasIssue = {
  id:string;ownerNodeId:string;title:string;kind:AtlasIssueKind;state:AtlasIssueState;
  severity?:"low"|"medium"|"high"|"critical"|"unknown";
  affectedNodeIds?:string[];evidenceIds?:string[];createdAt?:string;source?:"legacy"|"manual"|"code_review";
};
export type AtlasRelation = {
  from:string;to:string;kind:AtlasRelationKind;note?:string;
  status?:string;provenance?:string;
};
export type AtlasV3Overlay = {
  schemaVersion:3;
  nodeResponsibilities:Record<string,AtlasResponsibilityKind>;
  issues:AtlasIssue[];
  evidence:AtlasEvidence[];
  relations:AtlasRelation[];
};
/** Deterministic adapter: legacy knownIssues stay readable without double-counting. */
export function legacyIssues(nodes:Node[]):AtlasIssue[] {
  return nodes.flatMap(node=>(node.knownIssues||[]).map((title,index)=>({
    id:`legacy:${node.id}:${index+1}`,ownerNodeId:node.id,title,
    kind:"unclassified" as const,state:"open" as const,
    severity:"unknown" as const,source:"legacy" as const
  })));
}
/** A single owner is required; other affected nodes are references, not copies. */
export function validateAtlasOverlay(overlay:AtlasV3Overlay,nodes:Node[]):string[] {
  const ids=new Set(nodes.map(n=>n.id));
  const errors:string[]=[];
  const issueIds=new Set<string>();
  const evidenceIds=new Set<string>();
  if(overlay.schemaVersion!==3)errors.push("Unsupported Atlas schema version");
  for(const [id] of Object.entries(overlay.nodeResponsibilities))
    if(!ids.has(id))errors.push("Unknown responsibility node: "+id);
  for(const item of overlay.evidence){
    if(evidenceIds.has(item.id))errors.push("Duplicate evidence: "+item.id);
    evidenceIds.add(item.id);
    if(!ids.has(item.nodeId))errors.push("Unknown evidence node: "+item.nodeId);
  }
  const allowedIssueKinds=new Set<AtlasIssueKind>(["bug","integration","incomplete","missing_verification","improvement","architecture","unclassified"]);
  const allowedIssueStates=new Set<AtlasIssueState>(["open","in_progress","resolved","needs_verification"]);
  const allowedEvidenceKinds=new Set<AtlasEvidenceKind>(["code_review","ci_test","debian_test","manual_observation","unknown"]);
  for(const item of overlay.evidence)
    if(!allowedEvidenceKinds.has(item.kind))errors.push("Invalid evidence kind: "+item.id);
  for(const item of overlay.issues){
    if(!allowedIssueKinds.has(item.kind))errors.push("Invalid issue kind: "+item.id);
    if(!allowedIssueStates.has(item.state))errors.push("Invalid issue state: "+item.id);
    if(issueIds.has(item.id))errors.push("Duplicate issue: "+item.id);
    issueIds.add(item.id);
    if(!ids.has(item.ownerNodeId))errors.push("Unknown issue owner: "+item.ownerNodeId);
    for(const id of item.affectedNodeIds||[])
      if(!ids.has(id))errors.push("Unknown affected node: "+id);
    for(const id of item.evidenceIds||[])
      if(!evidenceIds.has(id))errors.push("Unknown evidence: "+id);
  }
  const relationIds=new Set<string>();
  for(const relation of overlay.relations){
    if(!ids.has(relation.from)||!ids.has(relation.to))
      errors.push("Unknown relation endpoint: "+relation.from+" -> "+relation.to);
    if(relation.from===relation.to)errors.push("Self relation: "+relation.from);
    const key=[relation.from,relation.to,relation.kind].join("|");
    if(relationIds.has(key))errors.push("Duplicate relation: "+key);
    relationIds.add(key);
  }
  return errors;
}
