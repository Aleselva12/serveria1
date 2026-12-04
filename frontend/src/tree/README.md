# Roadmap ad albero Cora

## Memoria — revisione 19 novembre 2026

T7.p1–p4 descrivono gli archivi già presenti con controlli sintetici distinti
per contesto proprietario, memorie persistenti, episodi e stato temporaneo.
I limiti dei test sono dichiarati nel catalogo; memory_e2e prova soltanto una nota
scritta/riletta da processi diversi. I risultati CI non certificano il Debian.
Il collegamento automatico degli episodi ai run è futuro, non una funzione
certificata dall'esistenza della tabella episodes.

T7.p6–p10 e le dodici nuove lune mostrano le decisioni ancora da costruire:
registro letterale, rielaborato, simbolico, biblioteca navigabile e memorie brevi.
Sono planned/idea, senza test associati a implementazioni inesistenti. T6 resta
responsabile del recupero. Il Custode T7.p5 è distinto dalle revisioni già presenti.
Vedere docs/MEMORY_DESIGN.md e docs/MEMORY_REVIEW_2026-11-19.md.

## Fonte strutturale

La fonte autorevole della **struttura** è ora **questa repository ServerIA**, nel file
`frontend/src/tree/cora-plan.snapshot.json`. `Aleselva12/qwe` è un archivio legacy:
non è più necessario aggiornare qwe né sincronizzare modifiche strutturali da lì.
Stelle, radici, tronco, rami, pianeti, lune e relazioni vengono revisionati qui,
con ID stabili e controllo delle dipendenze. Test e classificatore non creano
automaticamente nodi o relazioni.

La roadmap precedente resta nei dati storici. La pagina non modifica il
`localStorage` di Atlas e non inventa commit, versioni o risultati mancanti.

## Visualizzazione

La vista principale è una costellazione 2D con un unico albero connesso:

- **radici** in basso per dipendenze, hardware, modelli, librerie e basi operative;
- **tronco** centrale per orchestrazione e scheletro di sistema;
- **rami** in alto per funzionalità e programmi;
- stelle principali con pianeti/lune mostrati su selezione.

Zoom, trascinamento, pieno schermo e ritorno all'albero completo servono
all'esplorazione. Le schede espongono Passato/Presente/Futuro con i dati realmente
disponibili. La vecchia rappresentazione a elenco non è una seconda roadmap.

## Stato ed evidenze runtime

La struttura resta manuale, mentre Cora proietta automaticamente sopra i nodi:

- stato obiettivi da `project-status.generated.json`;
- esiti dal registro salute backend;
- mapping test→nodi senza modificare la gerarchia;
- evidenze storiche Atlas conservate separatamente in `atlas-evidence.json`.

`orchestrator_v1_contract` può fornire evidenza strutturale alle stelle del tronco
associate. Un test può cambiare stato/colore o segnalare un problema, non aggiungere,
spostare o fondere stelle.

## Classificatore locale

`RoadmapPriorities.tsx` usa il classificatore locale soltanto su **clic esplicito**.
La richiesta è limitata a un insieme bounded di task/nodi (attualmente massimo 8) e
passa problemi, obiettivi e contesto aggiuntivo al modello locale configurato da
`CORA_ROADMAP_CLASSIFIER_MODEL` (default `qwen3:1.7b`). L'API concede fino a 420 secondi all'inferenza. Le valutazioni completate sono conservate in PostgreSQL e alimentano le priorità visibili in Home.

Il classificatore serve a suggerire priorità/urgenza e a riassumere il contesto.
Non usa servizi cloud, non scrive file della roadmap, non chiama `updateRoadmap` e
non modifica automaticamente la mappa. Il proprietario decide ogni modifica
strutturale.

## Aggiornamento e collaudo

La sequenza W1/W2/W3 non viene più letta dal campo `nextWork` della snapshot.
Quando cambia la struttura in ServerIA, verificare ID, relazioni,
mapping delle evidenze e rendering. Per il collaudo sul Debian usare il commit
**effettivamente installato** dall'updater e verificare i servizi reali: una CI verde
o una snapshot nuova non certificano da sole il server in esecuzione.

Dopo ogni installazione l'API avvia da sola, una volta per commit installato e
circa 3 minuti dopo l'avvio, la stessa suite del pulsante collaudi
(`node_verification.auto_verify_release`), riusando le macchine scelte
nell'ultimo collaudo. Non riparte se per quel commit esiste già un collaudo
(anche interrotto) o se ne è in corso uno. Disattivabile con `CORA_AUTO_VERIFY=0`.


## Colori e descrizioni della verifica

La pagina mostra, in ordine: sequenza operativa, albero, analisi dei prossimi passi,
collaudi, cronologia dei controlli (OK → errore → ripristinato, `HealthTimeline.tsx`)
e comando di aggiornamento. “Aggiorna albero” rilegge registro e versione,
senza avviare test o inferenza; il pannello collaudi aggiorna gli stessi dati ad ogni
avanzamento. Le descrizioni della verifica usano la stessa funzione dei colori.
La nota statica è separata sotto “Descrizione di progetto”.

Il colore centrale viene da `starTone` in `roadmapEvidence.ts`. Un esito
corrente deve essere attribuibile al Debian e alla stessa revisione comunicata
da updater e API. Lo stato dichiarato si vede separatamente nell’indicatore S.

- Verde · funziona: collaudo funzionale superato e altri eventuali controlli
  diretti superati. Senza prova propria, verde solo se tutti i sottoelementi
  presenti sono verdi.
- Blu · prova circoscritta: test sintetico, contratto, controllo preliminare o
  riscontro storico. Per esempio, la prova memoria scrive e rilegge una nota di
  test in PostgreSQL.
- Giallo · verifica parziale o avviso: collaudo funzionale con copertura
  incompleta, avviso corrente o rifinitura manuale.
- Arancione · problemi da controllare: un controllo non E2E fallito, criticità
  documentate (`knownIssues`) o un sottoelemento rosso/arancione.
- Rosso · non funziona: un collaudo E2E reale fallito sulla versione attiva.
- Grigio pieno · non verificato: nessun esito valido (assente, scaduto, di un
  altro commit o fuori dal Debian). Non è un guasto.
- Grigio tratteggiato · non ancora presente: stato `planned`/`idea`.

Sottoelementi gialli o grigi non tolgono il verde a un nodo i cui controlli
passano; rami e aree sono verdi solo se tutte le loro stelle presenti lo sono.

Rami e aree delle radici aggregano i figli: verde se tutti i figli attivi sono
verdi, arancione per criticità miste e rosso se tutti quelli attivi hanno
un collaudo fallito. Un insieme di soli obiettivi non presenti rimane grigio.
Il verde di un contenitore è un riepilogo, non un nuovo collaudo E2E.

La revisione dell'API che ha eseguito il controllo deve corrispondere alla release attiva per attribuire l'esito a quella versione. Gli esiti sintetici e le evidenze storiche restano distinguibili dai collaudi E2E.

Sintesi, Albero ed Elenco condividono la stessa selezione di stelle. Il JSON
mantiene il catalogo completo in `nodes` e riporta filtri, conteggi e ID visibili
in `view`. `coverage` elenca i nodi presenti o parziali senza controllo
diretto, anche quando hanno prove storiche o verifiche nei sottoelementi.
`atlas` esporta responsabilità e criticità della snapshot V3. Le prove
CodeAtlas di sviluppo sono in `verification.developmentEvidence`.

## Protocolli di collaudo

`atlas-acceptance.json` raccoglie i criteri dei nodi scelti per il secondo giro di prove. `atlas-acceptance-evidence.json` conserva gli esiti per singolo nodo con ambito, data, ambiente e revisione. Nel dettaglio del nodo e nell’export questi riscontri sono consultabili accanto al registro Salute. Possono riferirsi a fixture o a release storiche e hanno un esito proprio.

Per ripetere i flussi Chromium, con una build Vite in `dist` e la versione corrispondente di Playwright Core e Chromium, eseguire dalla cartella `frontend`:

```bash
node tests/browser/atlante.cjs dist
```

Il test usa una fixture HTTP locale per il backend ed emula uno schermo mobile. I casi PostgreSQL sono in `tests/test_atlas_acceptance.py` e usano il database di collaudo della suite del repository.

## Prima estensione dei controlli

Quattro suite isolate riutilizzano unittest e il runner una tantum: esplorazione file, ciclo di vita file, accesso/confinamento e documenti Word. Undici ulteriori pianeti/lune ricevono associazioni esplicite, includendo le prove già disponibili per bozze MIME e PDF preventivi. Sono controlli sintetici: non certificano account Gmail, NAS, installazione Debian o browser reali. Il risultato compare nel registro condiviso e nella scheda del nodo, senza trasformare una simulazione in verde E2E.

## Estensione suite per nodi

`core/verify/tree_verification_suites.py` dichiara le suite riutilizzate, i nodi associati e i limiti della prova. Catalogo e runner leggono questa fonte. Un test controlla le corrispondenze con la snapshot e il mapping frontend. La scheda mostra la descrizione di ambito accanto agli esiti. Il conteggio della copertura diretta viene dal catalogo e dai controlli associati ai singoli ID.


Gli ambiti esplicitamente futuri (espansione GPU, espansione locale, NAS, ricerca modelli, trust futuro, bus distribuito, Custode, OCR e schede cliente) e i loro sottoelementi sono `planned`: 26 elementi riclassificati da parziali a non presenti. La struttura e gli identificativi restano invariati; gli altri parziali non vengono riclassificati senza evidenza.

## Indicatori indipendenti — tranche autonoma Atlas

Accanto al colore storico della mappa, ogni stella, pianeta e luna mostra due
indicatori: **S** (sviluppo dichiarato) e **C** (collaudi del solo nodo).
La legenda è disponibile accanto ai filtri. Gli indicatori compaiono anche nei dettagli
dei pianeti e delle lune; selezionando un sottoelemento, il suo titolo accompagna
sempre i suoi indicatori, senza attribuirli alla stella.

- Sviluppo: grigio per `planned`/`idea` o stato sconosciuto, blu per `partial`,
  verde per `present`. Un test superato non cambia lo sviluppo dichiarato.
- Collaudi: gli stessi colori del riepilogo, applicati alle sole prove del nodo.
  La scheda mostra tipo, data, ambiente e release per ogni riscontro.
- Un esito scaduto, privo di attribuzione, di un altro commit o solo CI non è un
  fallimento corrente del Debian. Un successo sintetico non certifica la funzione.
- Il colore centrale aggrega i sottoelementi. L’indicatore C del pianeta resta
  distinto dall’esito di una sua luna.

La funzione `verificationIndicator` usa il registro esistente, senza eseguire
nuovi test o inferenze. I test in `tree_indicators.test.mjs` coprono sviluppo,
provenienza, scadenza, fallimenti, conferme manuali e indipendenza del genitore.
La suite frontend controlla anche mapping, riferimenti e filtri esistenti.

## Localizzazione dei problemi e relazioni tipizzate (2026-11-09)

Le criticità note sono attribuite al **pianeta o alla luna responsabile** quando
il catalogo permette di identificare un ambito specifico. Un problema generale
non attribuibile con sufficiente precisione rimane sulla stella: non viene
assegnato arbitrariamente a un sottoelemento. La scheda della stella raccoglie
anche i problemi dei discendenti e mostra l'ID proprietario; filtri e copia
riepilogo includono gli stessi problemi localizzati. Un problema documentato
non è automaticamente un test fallito né una prova che il servizio sia guasto.

Le relazioni `depends_on`, `uses`, `communicates_with`, `produces_for` sono
integrate da `verified_by` (collegamento con l'ambito della verifica) e
`shares_evidence_with` (lo stesso risultato di test è utilizzato per più nodi).
Questi collegamenti sono **descrizioni architetturali proposte**, non nuovi
risultati di test, e non cambiano la gerarchia radici/tronco/rami. In particolare
un controllo condiviso non equivale a due collaudi indipendenti. La loro
rappresentazione nel pannello relazioni serve a rendere visibile la distinzione.

Per la prossima fase rimangono separati: censimento dei link al codice, revisione
delle classificazioni di implementazione, ridefinizione delle responsabilità
tra Planner/Runtime/Worker e revisione del classificatore delle priorità.

## Atlas V3 — fase 1: contratti, senza cambiare la facciata

Il catalogo ServerIA mantiene invariati tutti i nodi, i loro ID e la gerarchia.
Il campo `v3` nella snapshot introduce il registro canonico `issues`, la
struttura `evidence` e il dizionario `nodeResponsibilities`. Le relazioni
tipizzate rimangono nel campo top-level `relations`, senza duplicazioni.

- **Stella:** responsabilità riconoscibile; **pianeta:** capacità; **luna:**
  funzione specifica verificabile. La revisione delle singole assegnazioni
  avverrà nella fase 2, non viene inferita automaticamente da Graphify.
- **Issue:** un solo `ownerNodeId`, possibili `affectedNodeIds`, tipo, stato,
  gravità ed evidenze collegate. I 19 problemi esistenti sono migrati come
  `legacy`, `unclassified`, `open`, senza inventare gravità o verifiche.
- **Evidenza:** provenienza esplicita (codice, CI, Debian, osservazione manuale),
  ambito e commit quando noti; un collegamento non certifica il runtime.
- **Relazione:** dipendenza o uso tra nodi, distinta dalla parentela dell'albero.
- **Compatibilità:** `knownIssues` resta temporaneamente una proiezione V2
  per la pagina attuale. Non sommare `knownIssues` e `v3.issues`: sono gli
  stessi problemi. Durante la fase 2 si dovrà scegliere un unico punto di
  scrittura e migrare la lettura UI prima di eliminare la proiezione.

La fase 1 non modifica il rendering, i colori, il planner né i criteri dei
test esistenti. La fase 2 affronterà responsabilità, duplicazioni e confini
architetturali; solo dopo verrà aggiornata la facciata.

### Triage iniziale delle 19 criticità

Le 19 note legacy sono state classificate per **natura del lavoro** e non per
stato di salute. Nessuna nota viene convertita automaticamente in bug verificato.
La gravità resta `unknown`, lo stato `open` indica che il punto richiede ancora
una decisione o una prova, non che il componente sia guasto. Il registro V3
conserva testo e proprietario originari; la UI V2 continua a leggere la
proiezione `knownIssues`. I test controllano che le due rappresentazioni non
divergano durante la transizione.

## Atlas V3 — fase 2: revisione responsabilità, prima passata

Tutte le 45 stelle hanno ora una classificazione **proposta** in
`v3.nodeResponsibilities` (capacità utente, servizio interno,
infrastruttura, governance). La classificazione riguarda la responsabilità,
non l'esito dei test. Le decisioni motivate su sette confini trasversali sono
registrate in `v3.responsibilityReview`, con file di codice dove verificati.

Non sono stati spostati pianeti, lune o stelle: prima di modificare la
gerarchia occorre confrontare i confini funzionali a livello di sotto-nodo.
I confini T2/R6.2, T9/T4/F1, B1/B2/B3/D2 e T10/T11/D5 sono mantenuti
separati, con relazioni trasversali per le dipendenze. Il problema
dell'updater comune alle app richiede ancora un owner unico.

Questa revisione non certifica integrazione o funzionamento reale.

## Vista sintetica V3 — proposta, non nuova gerarchia

`v3.atAGlanceReview` propone tre livelli: panorama (radici/tronco/rami),
responsabilità (stelle raggruppate), operatività (pianeti/lune e prove).
I gruppi sintetici coprono una sola volta ciascuna stella del catalogo. Il
conteggio si ricava dalla snapshot e la proiezione conserva `parent`, ID e
stato dichiarato. Le relazioni trasversali
sono visualizzabili su richiesta, non linee permanenti nell'albero.
Un problema su una luna è mostrato come conteggio di attenzione nella stella
senza dichiarare guasto l'intero programma. Le verifiche runtime restano
separate dall'implementazione. Sei confini ambigui sono elencati come review
flags prima di un eventuale reparenting.

## Fase 2 — primo cambiamento strutturale canonico

La stella `T14` (Approvazioni ed effetti autorizzati) è stata **aggiunta
come obiettivo pianificato** nel tronco, con due pianeti e quattro lune
tutti `planned`. Non è una dichiarazione di approvazioni operative:
nessuna verifica runtime è attribuita a T14. La sua responsabilità è
distinta da `R6.2` (policy e permessi), `T2` (contratti capability) e
`T4` (stato dei run). Le dipendenze verso questi tre nodi sono proposte.

Il catalogo passa da 515 a 522 nodi: 46 stelle, 153 pianeti, 308 lune.
Le 515 identità storiche, i 19 problemi e i loro proprietari rimangono
invariati. T15 e T16 restano proposte esterne alla gerarchia, non
funzioni implementate. La posizione di T14 nella costellazione è
riservata senza rifacimento della pagina.

La vista sintetica e la revisione dei confini sono ancora proposte:
nessun test automatico o collaudo sul Debian è implicito nel cambio
di schema.

## Fase 3 — prima interfaccia compatta

`Constellation.tsx` offre ora due modalità senza duplicare la fonte dati:
**Sintesi** (predefinita nella panoramica) e **Albero** (costellazione
preesistente). La Sintesi legge `v3.atAGlanceReview.regionGroups`, mostra
Radici/Tronco/Rami, famiglie espandibili e stelle selezionabili. Ogni famiglia
riporta conteggi delle stelle, stelle future e problemi documentati dei
discendenti; ogni stella mostra pianeti e indicatori sviluppo/collaudi
separati. La selezione apre la vista orbitale dei pianeti e delle lune.
Le stelle pianificate hanno uno stile neutro tratteggiato.

La vista è responsiva e non cambia né il modello canonico né gli esiti dei
test. I problemi sono descritti come attenzioni, non automaticamente come
guasti. La costellazione resta disponibile con il comando **Albero**.
Sono richiesti build/test frontend e verifica visiva desktop/mobile
prima del merge.


## Recupero progettuale 2025 — 27 novembre 2026

Su richiesta esplicita del proprietario, la snapshot incorpora 53 nuovi nodi (1 stella, 9 pianeti, 43 lune) e 11 relazioni concettuali: 592 nodi totali, 47 stelle, 167 pianeti e 363 lune. I 539 nodi precedenti conservano ID, parent, stato ed evidenze. Tutti i nuovi nodi sono planned, senza mapping a test runtime o dichiarazioni di implementazione.

- T7: risonanza, inferenze, tipi di conoscenza, consolidamento/monitor e portabilità; T6 mantiene recupero e budget del contesto.
- T9: riuso dei piani, dipendenze e budget; T1/T3: ragionamento adattivo e capacità osservabili; T2: disponibilità tool e isolamento.
- R6.2/T14: guardiano deterministico, costituzione, rischio, consenso e notifiche; nessuna nuova autorità separata.
- T10/T11: replay isolato, diagnostica, verifiche avversariali e tracciabilità requisito-codice-test-uso.
- T17: nuova responsabilità trasversale di qualità degli output, distinta da collaudi tecnici T11 e autorizzazione R6.2. Tre pianeti: valutazione, revisione adattiva, misurazione e feedback.
- R3.2/worker/R5.2: benchmark, ammissione e versionamento, senza cambiare la scelta manuale delle risorse. T15/T16 rimangono candidati condizionali.

Priorità progettuali (non nuovi stati runtime): memoria/manutenzione e portabilità; poi planner/governance; qualità e risorse dopo misure hardware; replay e tracciabilità progressivi. Niente fine-tuning continuo, enclave o componenti infrastrutturali senza caso d'uso. Nessun contenuto privato delle conversazioni storiche pubblicato. La roadmap non implementa le funzioni, non cambia i collaudi già associati e non aggiorna il server.


### Decisioni del proprietario: autonomia progressiva (27 novembre 2026)

Le risposte del proprietario alle cinque questioni aperte definiscono direzione e traguardi, non permessi runtime né una nuova sequenza urgente.

| Area | Prima fase | Obiettivo finale | Nodi |
| --- | --- | --- | --- |
| Memoria | B: consolidamento ordinario autonomo; conferma per conflitti importanti e informazioni permanenti | Gestione autonoma senza manutenzione ordinaria del proprietario | T7.p5.m3, T7.p11 |
| Apprendimento | Strategie verificate automatiche; procedure permanenti controllate e reversibili; approvazione esplicita per codice, permessi e regole fondative | Miglioramento autonomo del sistema e delle procedure | T9.p4.m3, G1.p4.m3 |
| Identità | Struttura articolata di conoscenze fondative, principi, esperienza, preferenze e stile operativo | Autonomia nel definire ed evolvere la propria identità operativa | T7.p13 |
| Trasferibilità | Cambiare modello linguistico preservando il patrimonio | Migrare anche verso software differente | T7.p12.m3 |
| Proattività | Individuare problemi e proporre/eseguire attività a basso rischio autorizzate | Individuare, diagnosticare, pianificare, risolvere e verificare problemi in autonomia | T13.p4 |

Scelta architetturale proposta: autonomia operativa e identitaria distinta dalla titolarità dei permessi. La delega preventiva, circoscritta e revocabile (T14.p2.m4) può sostituire conferme puntuali quando appropriato; i confini finali di governance sono una decisione separata, non già autorizzata dalle aspirazioni di lungo termine. Nessuna concessione automatica di nuovi privilegi. I cicli autonomi devono avere budget, arresto, prove indipendenti, tracciabilità e rollback dove applicabile. Identità operativa non è una rivendicazione di coscienza.

Aggiunti 2 pianeti e 11 lune, tutti planned, oltre alle 53 aggiunte del recupero iniziale: 605 nodi, 47 stelle, 169 pianeti, 374 lune; 78 relazioni totali. Nessuna modifica ai 592 nodi precedenti, ai test di salute, alle policy in esecuzione o ai dati privati. I due nuovi pianeti riusano le stelle esistenti T7 e T13.

## Rimozione di Nextcloud (04/12/2026)

Decisione del proprietario: Nextcloud è stato rimosso dal server e da Cora. Dalla snapshot escono la stella `nextcloud` (D2), i suoi 4 pianeti e 8 lune, le 3 relazioni concettuali che partivano da lì e il problema documentato su `nextcloud.p2.m2`. La luna `R5.2.p3.m1` diventa "Immich". Restano 592 nodi: 46 stelle, 165 pianeti, 366 lune. I protocolli di collaudo `nextcloud.p1` e `nextcloud.p2` escono da `atlas-acceptance.json`.
