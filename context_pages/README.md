# Pagine di contesto del Supervisor

Il percorso integrato in `graph.py` seleziona contesto e capability per richiesta.
Il thinking dipende dai metadati e dal default del provider, non viene garantito da queste pagine.

Il Supervisor riceve sempre un bootstrap piccolo. Le pagine Markdown in questa
cartella vengono selezionate deterministicamente dal testo dell'utente; nessuna
seconda inferenza LLM viene usata per scegliere il contesto.

Ogni pagina eseguibile usa frontmatter TOML delimitato da `+++` e dichiara:

- trigger lessicali;
- capability/tool da esporre al modello;
- poche istruzioni specifiche del dominio.

Un messaggio casuale come `ciao` non carica pagine e non espone tool schema.
Le metriche del run registrano `context_pages`, `selected_tools` e
`selected_tool_count`.

Queste pagine sono il **bootstrap breve** del Supervisor, non sostituiscono la
documentazione di progetto. Quando un task di programmazione/sistema richiede
orientamento nella repository, la mappa documentale autorevole è
[`docs/AGENT_CONTEXT.md`](../docs/AGENT_CONTEXT.md): partire dal README root e
caricare soltanto i README specialistici pertinenti. Non precaricare integralmente
la documentazione in ogni turno.

La selezione automatica usa parole intere e frasi normalizzate, senza confronti
per sottostringa. Mail e Audio hanno pagine dedicate. Le continuazioni brevi
(per esempio `sì, procedi`) riprendono il tema precedente dell’utente;
gli estratti degli allegati non attivano strumenti.

La chat permette anche la scelta manuale per il singolo invio: `manual_tools`
assente o `null` usa la selezione automatica; una lista vuota esclude i tool.
Sono selezionabili gli strumenti del Supervisor e le deleghe agli specialisti,
che conservano i propri strumenti. La selezione non esegue un tool da sola e
non concede permessi. Le metriche registrano anche `tool_selection`.


## Profilo del proprietario

Dal 17 dicembre 2026 il profilo scritto in Gestione Memoria → Profilo torna in
ogni prompt, per tutti gli agenti, tramite `with_permanent_context` (massimo
`CORA_OWNER_PROFILE_CHARS`, default 2000 caratteri; `CORA_OWNER_PROFILE=0` lo
spegne). Il Supervisor lo omette quando l'utente sceglie i tool a mano o chiede
di non usare la memoria. La pagina `owner_context` resta: precarica il profilo
solo quando non è già nel prompt, senza esporre un tool aggiuntivo. Anche la memoria semantica non viene più
recuperata automaticamente in ogni turno: la pagina `memory` espone i relativi
tool quando il task lo richiede.

## Collegamento e limiti

`core/context_pages.py` carica soltanto Markdown con frontmatter, esclude questo README e seleziona al massimo tre pagine per punteggio lessicale/priorità. `graph.py` aggiunge le istruzioni comuni e gli eventuali dati precaricati. Le metriche dichiarano selezione e precaricamento, non una lettura completa della memoria.

In selezione automatica, `core/domain/library_routing.py` può aggiungere `library_list/search/read` e rimuovere gli strumenti di esplorazione repository per richieste sulla sola Libreria IA. La lista manuale prevale e viene validata in `core/chat_tools.py`; gli specialisti mantengono i propri strumenti governati. Il budget finito e i metadati del modello possono ancora impedire una richiesta: selezione non significa esecuzione riuscita.

Per verificare una modifica ai trigger, al contesto del proprietario o alla selezione dei tool, consulta i test in [`tests/`](../tests): `test_context_pages.py`, `test_owner_context_pages.py`, `test_chat_tools.py` e `test_library_routing.py`. [Audit del 25 ottobre](../docs/README_AUDIT_20261025.md): collegamento statico verificato, nessun collaudo di inferenza sul Debian reale.

## Indice e caricamento su richiesta (opt-in)

Con `CORA_SUPERVISOR_CONTEXT_INDEX=true` il Supervisor riceve, oltre alle pagine
selezionate dalle parole chiave, un indice di una riga per ogni pagina non caricata
(campo `summary` del frontmatter, oppure `title`). Se la richiesta riguarda una di
quelle aree, il modello chiama `context_page_tool` con l'id della pagina: riceve il
testo della pagina e, dalla chiamata successiva dello stesso turno, gli strumenti
elencati nel suo `tools`. Le pagine caricate così non restano attive nei turni
seguenti. La pagina `owner_context` richiede anche il permesso `inspect_owner`.

Il flag è spento di default. Con modelli senza supporto ai tool l'indice resta nel
prompt ma `context_page_tool` non viene associato, così la chat semplice continua a
funzionare. Una selezione manuale dei tool disattiva l'indice per quella richiesta.
Ogni nuova pagina deve avere un `summary` di una riga (verificato dai test).
