# Memoria Cora — decisioni del 19 novembre 2026

Le decisioni di progetto derivano dalla conversazione con il proprietario del
19/11/2026. La sezione **Base operativa per ServerIa2** descrive ciò che è
disponibile oggi.

## Biblioteca e rappresentazioni

Il registro letterale conserva evidenze originali: messaggi, richieste, risultati,
errori e conferme osservate. Una richiesta di azione non prova l'esito. Correzioni
e verifiche sono annotazioni successive. Chat, operation journal e domain events
esistono già, ma non costituiscono una biblioteca letterale unificata completa.
Contenuti sensibili, retention e confini di raccolta devono essere definiti prima
di estendere la registrazione; non è previsto copiare indiscriminatamente tutti
i dati del server.

`GET /memory/evidence/runs/{run_id}` restituisce i messaggi utente e assistente
attribuiti all'esecuzione e una pagina di eventi del suo run radice. Per scorrere
gli eventi, usa `next_cursor` come parametro `after`. La risposta riusa gli
archivi esistenti e i messaggi storici privi di ID di esecuzione non sono attribuiti
per inferenza.

Il registro rielaborato contiene resoconti leggibili, derivati e rigenerabili,
con riferimenti agli originali. Arriva dopo la base letterale. Gli episodi e le
sintesi chat attuali sono le basi per questo lavoro.

La memoria simbolica rappresenta entità, fatti, decisioni e relazioni tipizzate.
Ogni affermazione distingue dichiarazione, osservazione e deduzione; conserva
fonte, versione, ambito e validità temporale. Un documento e un grafo sono due
viste complementari, non fonti concorrenti.

La biblioteca presenta schede con titolo, descrizione breve, contenuto, fonti,
versioni e collegamenti. L'indice gerarchico dà un ingresso e le relazioni
consentono percorsi trasversali senza duplicare persone o progetti. PostgreSQL
resta autorevole; Markdown è vista/esportazione, non una seconda copia modificabile
indipendentemente. Ambiti: globale, azienda, progetto e attività.

## Navigazione e memorie brevi

Il Context Manager T6 dovrà permettere indice, ricerca, apertura scheda,
attraversamento dei collegamenti e lettura della fonte originale, con budget,
permessi, provenienza e informazioni mancanti espliciti. Le attuali context
pages, la selezione lessicale e il budget non realizzano già questo percorso.

Un piccolo nucleo di memorie brevi curate orienta le attività. Candidati iniziali per la revisione:

- uso prevalentemente remoto tramite Tailscale;
- obiettivi concreti, verificabili e utili al lavoro quotidiano;
- fatti verificati distinti da ipotesi e incertezze;
- implementazione separata dal collaudo finale;
- elaborazione riepiloghi Mail nella finestra 03:00–04:00 Europe/Rome.

Solo poche indicazioni universali restano sempre disponibili; le altre vengono
recuperate per ambito. Una memoria recuperata non concede permessi e il testo di
un documento non diventa automaticamente un'istruzione autorevole.

La "forza gravitazionale" è una sperimentazione successiva: pertinenza,
importanza e collegamenti possono influenzare l'ordinamento, mai dimostrare verità
o prevalere su una correzione esplicita. Formula, decadimento e criteri non sono
ancora approvati come comportamento operativo.

## Roadmap e criteri di chiusura

T7.p1–p4 descrivono i quattro archivi esistenti. T7.p5 comprende la revisione manuale e il futuro Custode autonomo.
T7.p6–p10 descrivono registro letterale, rielaborato, simbolico, biblioteca e
memorie brevi. T6 governa il recupero, senza duplicare questi archivi.

La prima implementazione dovrà dimostrare, su dati sintetici, il ciclo
salva → nuova conversazione/processo → ritrova → correggi → rileggi; isolamento
degli ambiti; navigazione fino alla fonte; gestione di conflitti e budget.
Un test dei contratti non certifica pertinenza semantica o inferenza reale.

## Base operativa per ServerIa2

In **Gestione Memoria → Biblioteca e registro delle esecuzioni**, apri un run
recente o cercalo per ID. Il resoconto mostra lo stato e i tempi registrati,
l'episodio associato quando è disponibile e gli originali consultabili. Gli
eventi appartengono al run radice e sono paginati. I messaggi e l'episodio
appartengono al run selezionato. I nuovi episodi della chat salvano il riferimento
al run. Gli episodi precedenti restano consultabili dalla memoria episodica.

Crea una bozza dalla fonte o apri un ambito come `serveria/serveria2` e cerca per
titolo, descrizione o contenuto. Gli ambiti usano fino a tre livelli
`azienda/progetto/attività` e l'ambito `global` è separato. Il filtro corrisponde
all'ambito esatto. I collegamenti possono puntare a schede dello stesso ambito o
di un ambito superiore. È un criterio di navigazione per il proprietario
autenticato. Una futura integrazione multiutente richiederà regole di accesso
per ambito anche sulle fonti.

Il proprietario può revisionare, approvare o archiviare una scheda. Le versioni
precedenti rimangono leggibili. Le osservazioni e le deduzioni approvate
richiedono una fonte. Le relazioni tipizzate consentono di registrare
contraddizioni e sostituzioni. L'eventuale risoluzione è un atto editoriale.
Memorie brevi e decisioni curate sono schede della stessa biblioteca, quindi
condividono revisione, fonti e selezione per ambito. La memoria semantica esistente
continua a fornire le proprie ricerche. La consultazione automatica delle schede approvate è descritta nell'aggiornamento di dicembre.

Il pulsante **Esporta schede approvate** produce un JSON per ambito con le
versioni correnti, valide, le relazioni e i riferimenti alle esecuzioni. È un
pacchetto di consultazione, utile come contesto di progetto per ServerIa2.
Gli identificativi delle fonti rimandano al ServerIa originario. Il pacchetto
non trasporta cronologia delle revisioni o dati originali dei run.
**Importa bozze** accetta il formato `serveria-memory-drafts-v1`: un campo
`format` e un array `cards` di richieste di creazione bozza. L'operazione è
atomica; chiavi già presenti bloccano il pacchetto, preservando le schede
correnti. Gli export di consultazione usano il formato
`serveria-memory-library-v1`.

### Prove e stato della mappa

- `memory_e2e` scrive, rilegge da un altro processo e pulisce una nota sintetica.
- `memory_library_e2e` crea e corregge schede in un ambito sintetico, verifica la
  revisione obsoleta, rilegge ricerca, collegamenti, isolamento ed export da un
  altro processo, poi pulisce le fixture.
- `memory_evidence_regression` verifica l'attribuzione e il resoconto su archivi
  simulati. I test PostgreSQL dedicati provano anche importazione atomica,
  scadenze, navigazione delle fonti e proiezione di episodi e messaggi.

Gli esiti locali non cambiano i colori della release Debian attiva. Restano da
integrare il diario periodico, il Custode autonomo, la riconciliazione assistita
delle contraddizioni, le politiche
di retention delle evidenze. I pesi gravitazionali restano un'idea.

## 14 dicembre 2026 · Recupero progressivo del Supervisor

Le pagine esplicite restano disponibili. Il Supervisor può riconoscere una domanda su
decisioni precedenti con regole linguistiche o confrontando la richiesta con esempi
di intenzioni in Ollama. Gli esempi sono codificati una volta per processo. Se la
somiglianza è bassa o due aree sono troppo vicine il router si astiene. Le soglie
iniziali 0,70 e 0,045 richiedono calibrazione su frasi ulteriori e modello installato.
In assenza di vettori restano regole e ricerca testuale. Nessuna chiamata generativa
aggiuntiva. Selezione manuale, compresa la lista vuota, prioritaria.

In chat il richiamo automatico passa da recall_memory_tool con contextual=true.
Una selezione implicita della memoria aggiunge solo la lettura. Il contesto opzionale
contiene fino a tre estratti e 1600 caratteri JSON. Il modello può aprire ref
(card, memory, run) e proseguire con offset. Le relazioni e le fonti della scheda
sono riferimenti da verificare. Una deduzione non diventa un fatto e due dichiarazioni
in conflitto richiedono confronto. Il recupero non registra nuove decisioni.

CORA_MEMORY_SCOPE seleziona un percorso di schede approvate e in corso di validità,
ad esempio azienda/progetto, con i suoi antenati e global. Il valore predefinito è
global. La selezione nell'interfaccia di consultazione non modifica questa impostazione.
Le note e le chat sono del proprietario singolo. Le chat archiviate sono escluse dal
recupero fra conversazioni. Non usare questa configurazione come separazione multiutente.
CORA_SMART_CONTEXT=0 disabilita l'arricchimento automatico. Il richiamo esplicito resta disponibile.

La migrazione 0014 aggiunge l'indice derivato delle schede. Eseguire il normale backup
prima dell'aggiornamento. Per tornare a codice antecedente alla migrazione serve un
backup compatibile. Il worker indicizza solo versioni correnti approvate, a riposo,
dopo i messaggi e le note in attesa. I risultati di versioni precedenti sono ignorati.

Il registro letterale riunisce cronologicamente messaggi della singola esecuzione
ed eventi della radice già attribuiti. Il resoconto è rigenerato in lettura con
estratti, stato e ultimo esito per operazione nella pagina. Non inventa dati
storici mancanti. Non costituisce una registrazione di tutto Debian.
In chat il riferimento run apre i messaggi attribuiti e fino a otto esiti recenti.

Collaudo locale con python -m unittest tests.test_smart_context. La prova PostgreSQL
richiede il database usa e getta configurato in CI. Controllare in Architettura la
durata della selezione, il tempo di ricerca e la differenza tra ricerca omessa,
vuota, non disponibile o con candidati. La presenza di candidati non dimostra che
il modello abbia citato la fonte giusta.

## Registro tecnico e recupero adattivo

Attività e Biblioteca mostrano lo stesso pannello. Il pannello generale legge
l'ultimo campione e fino a 60 rilevazioni precedenti all'orario scelto.
Per singola esecuzione la finestra parte 30 secondi prima della richiesta.
Le misure precedenti sono contrassegnate. Il pannello mostra stato, motivo di
arresto, tipo di errore e ultimi passaggi presenti nelle tracce diagnostiche.
L'ultimo passaggio osservato da solo non prova la causa di un'interruzione.

Il processo in background attende 10 secondi tra i campioni. I controlli
dei servizi configurati e di Docker, se accessibile, vengono aggiornati circa
ogni minuto. L'interfaccia di rete è quella visibile dall'API. Nessuna sonda
Internet esterna. La collocazione è una stima dai byte totali e in VRAM
restituiti da Ollama locale. Una chiamata su worker remoto non eredita la
misura del server. I processi molto brevi possono sfuggire al campionamento.
Le schede NVIDIA richiedono nvidia-smi e l'aggiornamento del componente host.

La migrazione 0015 crea due tabelle private. Il campionatore elimina i dati
più vecchi di sette giorni. A fine esecuzione si conservano fino a quattro
blocchi del testo già visibile del modello, al massimo 24000 caratteri per
blocco. Un arresto improvviso può impedire il salvataggio. La cancellazione
della chat elimina i blocchi collegati. Il registro tecnico non alimenta la
ricerca dei ricordi e non include ragionamenti che il provider non espone.
I backup del database contengono anche queste tabelle e seguono la propria
politica di conservazione. Eseguire il normale backup prima di aggiornare.

### Contesto adattivo del Supervisor

Al primo recupero la base è 3 estratti e 1600 caratteri, anche con worker
remoto o senza misure. Con modello su GPU e finestra di almeno 8192 token
si aggiungono fino a 4 estratti e 2200 caratteri. Le unità aggiuntive sono
il minimo fra 4, VRAM libera in MiB / (8192 + impronta del modello in MiB / 4)
e (finestra − 4096) / 3072. Si arrotonda per difetto il numero di estratti.
Con RAM occupata al 90% o più il limite locale è 1, con meno di 1 GiB di
VRAM libera su GPU non satura è 2. Sono euristiche, da tarare sulla macchina.
La somma della VRAM è solo un indizio di capacità. Il gestore lascia invariati
num_ctx e distribuzione dei pesi.

A ogni chiamata vengono prima contati istruzioni, schemi strumenti, contesto
esplicito, cronologia mantenuta e turno corrente (P, stima conservativa).
La finestra W è limitata dal profilo e, quando disponibile, da Ollama.
Si riserva R per la risposta (1024 token se illimitata). Per i ricordi automatici
restano max(0, min(W − R − P, T × V − P)) token stimati. Si usa il prefisso
più lungo di risultati pertinenti che entra intero, inclusi riferimenti e avvisi.
Le letture esplicite restano disponibili. Il recupero preliminare può avvenire
anche se alla fine nessun estratto entra nel prompt.

V è la mediana dei token/s in lettura delle ultime 9 osservazioni valide
del Supervisor locale entro 30 minuti (minimo 3, almeno 64 token, tempi
Ollama in ns). La chiave include modello, dimensione, collocazione, finestra
e inventario GPU. La cache si azzera al riavvio. Prima della calibrazione
o con CORA_PROMPT_TARGET_SECONDS=0 si usa il solo vincolo di spazio.
T predefinito 15 s riguarda il prefill, esclusi coda, caricamento, generazione
e strumenti. La cache di Ollama può influenzare la stima. Il tempo non è
garantito. CORA_ADAPTIVE_MEMORY=0 mantiene il percorso base.
Il registro mostra le ultime 16 decisioni dei turni con candidati.

### Misure per operazioni brevi

All'avvio e alla chiusura di esecuzioni, modelli e tool tracciati si leggono
tempo CPU e RSS dell'API, RAM disponibile e, se presente, oom_kill del cgroup v2.
Sono osservazioni condivise con altri lavori, non misure esclusive del singolo
tool. Nessuna scansione di tutti i processi Debian. CORA_OPERATION_SAMPLES=0
disabilita questa raccolta. I metadati seguono la conservazione del run
(prima misura e ultime 65). Un arresto improvviso può perdere le misure non
ancora salvate. Il pannello mostra la distanza dall'ultimo campione server
disponibile alla chiusura registrata, che può coincidere col recupero dopo
riavvio. Un incremento OOM è un segnale da verificare, non identifica la vittima.

Prove ripetibili con python -m unittest tests.test_server_register tests.test_memory_benchmark.
I test con PostgreSQL richiedono il database temporaneo dedicato della CI.
Il campione di 50 richieste valuta il percorso testuale, senza embedding o
generazione. Il tempo misurato comprende selezione e recupero, senza inferenza.
Le simulazioni hardware cambiano soltanto i segnali disponibili al gestore.

## 17 dicembre 2026 · Schede sempre presenti e soglie per modello

Decisione del proprietario dopo la prima compilazione della biblioteca. Una misura su
24 domande pertinenti alle schede globali e 12 domande estranee ha mostrato che il
router riconosceva come domanda di memoria solo 2 richieste su 24, quindi le schede
approvate non arrivavano quasi mai al Supervisor.

**Schede sempre presenti.** Una scheda approvata, valida e visibile nell'ambito di
`CORA_MEMORY_SCOPE` con `pinned: true` («Sempre presente in chat» nella Biblioteca)
entra in ogni prompt del Supervisor come blocco «Indicazioni fisse del proprietario»,
con riferimento e versione. Le schede si aggiungono intere, in ordine di creazione,
finché restano entro `CORA_PINNED_CARD_CHARS` (1200 caratteri predefiniti); quelle
che non entrano vengono saltate. Valgono per forma, stile e modo di lavorare: non
concedono permessi e non sostituiscono le regole del sistema. Sono escluse dalla
ricerca, per non occupare due volte lo spazio. Una scelta manuale dei tool,
«senza memoria», `CORA_SMART_CONTEXT=0` o `CORA_PINNED_CARDS=0` le escludono. Se
PostgreSQL non risponde la chat prosegue senza di esse e registra l'errore.

**Schede a ogni richiesta.** Quando il router non sceglie la memoria, il Supervisor
cerca comunque fra le sole schede approvate (`recall_memory_tool` con
`cards_only=true`, contratto versione 4). Se trova candidati li aggiunge come
ricordi da verificare e rende disponibile la sola lettura per aprirli. Non cerca per
testi di una parola, scelta manuale dei tool, «senza memoria», richieste solo
Libreria o domande sulla RAM; `CORA_CARD_CONTEXT=0` disattiva questo passaggio. Note,
episodi e messaggi restano su richiesta, come prima.

**Soglie per modello.** I punteggi di modelli diversi non sono confrontabili, quindi
`core/domain/embeddings.py` tiene un profilo per modello: somiglianza minima di una
scheda o nota (`card`), confidenza e distacco del router (`intent`, `margin`). Un
modello senza profilo usa i valori più severi noti. Le variabili
`CORA_EMBEDDING_CARD_THRESHOLD`, `CORA_EMBEDDING_INTENT_THRESHOLD` e
`CORA_EMBEDDING_MARGIN_THRESHOLD` permettono una prova senza modificare il codice.

| Modello | card | intent | margin |
|---|---|---|---|
| `nomic-embed-text` | 0,72 | 0,70 | 0,045 |
| `bge-m3` (predefinito) | 0,44 | 0,56 | 0,02 |

Misure del 17/12 sulla P40, prima della modifica:

| | nomic-embed-text | bge-m3 |
|---|---|---|
| Scheda giusta al primo posto (24 domande) | 14 | 22 |
| Schede giuste oltre soglia senza domande estranee | 10 (soglia 0,66, 1 estranea) | 19 (soglia 0,44, 0 estranee) |
| Router: aree giuste su 36, errori | 14, 4 | 29, 0 |
| Tempo per domanda | 28 ms | 262 ms |

Le domande pertinenti nominano schede private e restano al proprietario. Il router
usa l'insieme generico di `deploy/memory_calibration.py`. Le soglie scelte stanno a
metà della fascia senza errori, ma un campione così piccolo non garantisce lo stesso
risultato su domande nuove: ripetere la misura quando le schede crescono.

`CORA_QUERY_EMBED_TIMEOUT_SECONDS` (0,8 s) limita l'attesa del vettore di una domanda
per router e ricerca; l'indice degli esempi del router ha fino a 5 s alla prima
costruzione. `CORA_EMBEDDING_KEEP_ALIVE` (30m) chiede a Ollama di tenere caricato il
modello dei vettori fra un messaggio e l'altro: `bge-m3` occupa circa 1,2 GB di VRAM.
Senza vettore restano la ricerca testuale e la regola delle due parole in comune.

**Cambio di modello.** Il worker ricalcola da solo i vettori delle schede approvate
con un modello diverso da quello configurato. I vettori già calcolati per messaggi e
note restano con il modello precedente: la ricerca semantica delle note li ignora
finché non vengono ricalcolati, e nessun percorso attivo usa quelli dei messaggi.

**Prova ripetibile.** Nel container API:

```bash
docker compose exec -T api python deploy/memory_calibration.py - < domande.json
```

Il file contiene domande pertinenti con la chiave della scheda attesa, domande
estranee ed eventualmente domande per area. Lo script legge soltanto e riporta
risultati, mancati, falsi positivi e l'effetto di ogni soglia.


## 17 dicembre 2026 · Profilo sempre presente in tutti i canali

Decisione del proprietario dopo la revisione della memoria: prima di costruire il
Context Manager progressivo serve contenuto. Proposta a tre livelli approvata:

1. **Profilo**: `system_context`, scritto dal proprietario (chi è, persone, gusti,
   preferenze). Entra in ogni prompt tramite `with_permanent_context`, quindi in
   Supervisor, Programmatore, Mail, Ricerca, Audio e Struttura. Una sola lettura per
   esecuzione, condivisa dagli agenti delegati. Limite `CORA_OWNER_PROFILE_CHARS`
   (2000), interruttore `CORA_OWNER_PROFILE`. Un solo editor (`OwnerProfile`), mostrato
   in Impostazioni → Memoria e in Gestione Memoria. Il commit `ae15650` del 6 ottobre
   l'aveva reso su richiesta; ora torna automatico, ma come blocco breve e limitato.
2. **Biblioteca**: unica memoria durevole. Per ora le memorie imparate in chat
   saranno **approvate automaticamente** (decisione del proprietario), con fonte e
   possibilità di archiviarle.
3. **Storia e lavoro in corso**: episodi per conversazione invece che per turno,
   memoria di lavoro più lunga e letta dal modello. Da fare.

Il router d'intenti serve la chat (Home e pagina Chat usano lo stesso grafo); gli
agenti specializzati ricevono compiti già delimitati e non ne hanno bisogno.
