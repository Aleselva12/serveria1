"""Read-only inventory of declared tools and registered HTTP operations.

No model, connector or tool is executed by this inspection.
"""
from __future__ import annotations

import ast
from pathlib import Path

from core.tool_backlog import FILE_TOOL_BACKLOG, api_integration

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    ("tools.py", "graph.py", "supervisor_tools", "Cora / Supervisor", "Sistema e memoria"),
    ("programmer_agent/programmer_tools.py", "programmer_agent/programmer_graph.py", "PROGRAMMER_TOOLS", "Programmer Agent", "Programmazione"),
    ("structure_agent/structure_tools.py", "structure_agent/structure_graph.py", "STRUCTURE_TOOLS", "Structure Agent", "Struttura e pianificazione"),
    ("search_agent/search_tools.py", "search_agent/search_graph.py", "LOCAL_RESEARCH_TOOLS", "Local Research Agent", "Documenti"),
    ("audio_agent/audio_tools.py", "audio_agent/audio_graph.py", "AUDIO_TOOLS", "Audio Agent", "Audio"),
    ("email_agent/email_tools.py", "email_agent/email_graph.py", "EMAIL_TOOLS", "Email & Quotes Agent", "Email e preventivi"),
)


def _parse(path: Path):
    return ast.parse(path.read_text(encoding="utf-8"))


def _tool_functions(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            isinstance(d, ast.Name) and d.id in {"tool", "agent_tool"}
            or isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id in {"tool", "agent_tool"}
            for d in node.decorator_list
        ):
            yield node


def _binding(tree, list_name, root=ROOT, seen=None):
    seen = set() if seen is None else seen
    if list_name in seen:
        return set()
    seen = seen | {list_name}
    names = set()
    for node in tree.body:
        if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == list_name for t in node.targets) or
            isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == list_name):
            # Include names in literal lists, concatenations and starred lists.
            for ref in (n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)):
                expanded = _binding(tree, ref, root, seen)
                if not expanded:
                    for imp in (n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module):
                        alias = next((a for a in imp.names if (a.asname or a.name) == ref), None)
                        imported_path = root / (imp.module.replace(".", "/") + ".py")
                        if alias and imported_path.is_file():
                            imported_tree = _parse(imported_path)
                            expanded = _binding(imported_tree, alias.name, root, seen)
                            factory = next((f for f in imported_tree.body if isinstance(f, ast.FunctionDef) and f.name == alias.name), None)
                            if factory and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == ref for n in ast.walk(node.value)):
                                declared = {f.name for f in _tool_functions(factory)}
                                expanded = {n.id for ret in ast.walk(factory) if isinstance(ret, ast.Return) for n in ast.walk(ret) if isinstance(n, ast.Name)} & declared
                            break
                names.update(expanded or {ref})
    return names


def _uses_list(tree, list_name):
    return any(isinstance(n, ast.Call) and
               (isinstance(n.func, ast.Name) and n.func.id == "ToolNode" or
                isinstance(n.func, ast.Attribute) and n.func.attr == "bind_tools") and
               any(isinstance(a, ast.Name) and a.id == list_name for a in n.args)
               for n in ast.walk(tree))


def flatten_routes(routes):
    for route in routes:
        nested = getattr(route, "original_router", None)
        if nested is not None:
            yield from flatten_routes(nested.routes)
        else:
            yield route


def executable_entries():
    from core.governance import capability_manifest, executables, load_capabilities
    load_capabilities()
    owners = {source[:-3].replace("/","."):(owner,group) for source,_,_,owner,group in SOURCES}
    actor_owners = {e["actor"]:owners.get(e["fn"].__module__,("", ""))[0] for e in executables.values() if e["fn"].__module__ in owners}
    entries = {}
    for e in executables.values():
        fn, contract = e["fn"], e["contract"]
        if fn.__module__ not in owners and fn.__module__ != "core.calendar_tools": continue
        source = fn.__module__.replace(".","/")+".py"
        ident = source+":"+fn.__name__
        group = owners.get(fn.__module__,("","Calendario"))[1]
        if fn.__module__ == "tools":
            group = "Deleghe agli agenti" if contract.effect == "delegate" else "Memoria" if "memory" in fn.__name__ or fn.__name__ == "remember_tool" else "Sistema"
        entry = entries.setdefault(ident,dict(id=ident,name=contract.name,description=" ".join(contract.description.split()),
            group=group,kind="tool",status="unconnected",agents=[],source=source,
            parameters=list(contract.input_schema.get("properties",{})),capabilities=[],
            detail="Contratto eseguibile del registry. Collegamento strutturale; credenziali e risorse vanno verificate separatamente."))
        entry["capabilities"].append(capability_manifest(e))
        if e["connected"]:
            entry["status"] = "connected"
            owner = actor_owners.get(contract.actor,contract.actor)
            if owner not in entry["agents"]: entry["agents"].append(owner)
    return list(entries.values())


def inventory(routes=(), root: Path = ROOT):
    routes = list(flatten_routes(routes))
    entries, errors = [], []
    if root == ROOT:
        entries.extend(executable_entries())
    for source, graph, list_name, owner, group in (SOURCES if root != ROOT else ()):
        try:
            tree = _parse(root / source)
            bound = _binding(tree, list_name, root)
            attached = _uses_list(_parse(root / graph), list_name)
            for fn in _tool_functions(tree):
                connected = attached and fn.name in bound
                function_group = group
                if fn.name.startswith("calendar_"):
                    function_group = "Calendario"
                elif source == "tools.py":
                    function_group = ("Deleghe agli agenti" if fn.name.endswith("agent_tool") else
                                      "Memoria" if "memory" in fn.name or fn.name == "remember_tool" else "Sistema")
                entries.append(dict(id=f"{source}:{fn.name}", name=fn.name,
                    description=" ".join((ast.get_docstring(fn) or "Tool senza descrizione.").split()),
                    group=function_group, kind="tool", status="connected" if connected else "unconnected",
                    agents=[owner] if connected else [], source=source,
                    parameters=[a.arg for a in fn.args.args],
                    detail="Presente nel codice. Credenziali, modelli e permessi restano necessari per l’esecuzione."))
        except (OSError, SyntaxError) as error:
            errors.append(f"{source}: {type(error).__name__}")

    # Tool modules added by concurrent calendar work: discover declarations and
    # prove attachment through the actual graph imports/list references.
    known = {s[0] for s in SOURCES} | {"local_tools.py"}
    candidates = set(root.glob("*tools.py")) | set((root / "core").glob("*tools.py")) | set(root.glob("*_agent/*tools.py"))
    for path in sorted(candidates) if root != ROOT else ():
        relative = path.relative_to(root).as_posix()
        if relative in known or any(p in {".venv", "node_modules", ".git"} for p in path.parts):
            continue
        try:
            for fn in _tool_functions(_parse(path)):
                if not fn.name.startswith("calendar_"):
                    continue
                # Calendar tools are classified only as declared until their
                # explicit presence in the supervisor list can be established.
                agents = []
                for source, graph, list_name, owner, _ in SOURCES:
                    if (root / source).is_file() and (root / graph).is_file() and _uses_list(_parse(root / graph), list_name) and fn.name in _binding(_parse(root / source), list_name, root):
                        agents.append(owner)
                connected = bool(agents)
                entries.append(dict(id=f"{relative}:{fn.name}", name=fn.name,
                    description=" ".join((ast.get_docstring(fn) or "Operazione calendario.").split()),
                    group="Calendario", kind="tool", status="connected" if connected else "unconnected",
                    agents=agents, source=relative,
                    parameters=[a.arg for a in fn.args.args], detail="Disponibilità strutturale; non è un test di esecuzione."))
        except (OSError, SyntaxError) as error:
            errors.append(f"{relative}: {type(error).__name__}")

    connected_names = {e["name"] for e in entries if e["kind"] == "tool" and e["status"] == "connected"}
    # Explicit integration backlog distinguishes missing wrappers from direct UI APIs.
    for route in routes:
        path = getattr(route, "path", "")
        if path in {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc", "/tools/inventory", "/tools/definition"}:
            continue
        group = ("Automazioni" if path.startswith(("/tools/drafts", "/tools/runs", "/tools/schedules")) else
                 "Permessi e approvazioni" if path.startswith("/api/v1/permissions") or path.startswith("/api/v1/approvals") else
                 "Runtime" if path.startswith("/api/v1/runtime") else
                 "File server" if "/server/files" in path else "Libreria IA" if "/library/files" in path else
                 "Architettura e tracce" if "/architecture/" in path or path.startswith("/api/v1/runs") else "Calendario" if "calendar" in path else "Memoria" if path.startswith("/memory") else
                 "Conversazioni" if path.startswith("/conversations") else "Sistema")
        for method in sorted(getattr(route, "methods", ()) or ()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            status, required_tool, integration_detail = api_integration(path, method, connected_names)
            entries.append(dict(id=f"api:{method}:{path}", name=f"{method} {path}",
                description=getattr(route, "summary", None) or (getattr(route, "name", "Operazione backend").replace("_", " ")),
                group=group, kind="api", status=status, agents=[], source="API registrata",
                parameters=[], detail=integration_detail, required_tool=required_tool))

    planned = [
        ("calendar_list_events", "Calendario", "Elenco eventi in un intervallo di date."),
        ("calendar_get_event", "Calendario", "Dettagli di un evento."),
        ("calendar_create_event", "Calendario", "Proposta di creazione di un evento."),
        ("calendar_update_event", "Calendario", "Proposta di modifica di un evento."),
        ("calendar_delete_event", "Calendario", "Proposta di eliminazione di un evento."),
        ("Avvio da eventi e pubblicazione agli agenti", "Automazioni", "Le bozze si eseguono a mano o per giorno e ora. L’avvio da eventi e l’assegnazione dei flussi agli agenti sono da progettare."),

        ("Allegati della chat", "Documenti", "Controllo UI predisposto; caricamento e associazione ai messaggi da implementare."),
        ("Microfono live opzionale", "Audio", "Funzione rinviata e non implementata. Le registrazioni salvate si caricano già dalla pagina Audio."),
    ]
    names = {e["name"] for e in entries}
    if (root / "core/domain/chat_attachments.py").is_file() or any(getattr(r, "path", "").startswith("/api/v1/chat/attachments") for r in routes):
        planned = [p for p in planned if p[0] != "Allegati della chat"]
    planned.extend(FILE_TOOL_BACKLOG)
    for name, group, description in planned:
        if name not in names:
            entries.append(dict(id=f"planned:{name}", name=name, description=description,
                group=group, kind="planned", status="planned", agents=[], source="Predisposizione / lavoro in corso",
                parameters=[], detail="Non utilizzabile nella versione di codice osservata. Non è una funzione operativa."))
    return {"entries": entries, "errors": errors, "scope": "Tool agenti, integrazioni mancanti e API dirette dell’interfaccia sono distinti. Le automazioni grafiche hanno API di esecuzione e di pianificazione. L’inventario mostra i punti d’ingresso e il lavoro previsto."}
