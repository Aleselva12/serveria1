# Aggiornamenti richiesti dal proprietario

## Telemetria hardware del server

`GET /host/telemetry` usa il token interno del bridge e restituisce temperatura CPU,
temperatura GPU e utilizzo GPU. Le letture arrivano da hwmon di Linux e, per NVIDIA,
da `nvidia-smi` eseguito sul Debian, con lo stesso utente del servizio updater.
La homepage mostra «—» per le letture assenti. Per un updater precedente Cora
prova a leggere le metriche visibili al proprio processo.

Se le letture mancano dopo l'aggiornamento, verifica la versione dell'updater in
Sistema → Aggiornamenti e controlla che l'utente del servizio possa eseguire
`nvidia-smi --query-gpu=name,utilization.gpu,temperature.gpu --format=csv,noheader,nounits`.
Per una CPU Intel verifica che Debian esponga i sensori `coretemp` sotto
`/sys/class/hwmon`. Se manca il bridge aggiornato, segui la procedura di
aggiornamento dell'updater riportata in questa pagina.

## Due percorsi distinti

L'updater serve oggi due flussi che condividono lo stesso motore host ma non vanno
confusi:

1. **Aggiornamento diretto di Cora da `main`**: dalla pagina Aggiornamenti il
   proprietario preme **Prepara aggiornamento da GitHub**. Il backend chiede
   all'updater un workspace dal branch `main`, salva il commit esatto, costruisce
   API/web e completa le verifiche. Solo dopo che il candidato è pronto compare
   l'azione di installazione e serve una conferma esplicita.
2. **Rilascio del Programmatore**: un workspace Git separato contiene modifiche
   richieste dal proprietario; viene committato, verificato, eventualmente pubblicato
   su un branch GitHub e applicato con il normale ciclo di rilascio.

In entrambi i casi il commit candidato è immutabile durante build/verifica e non
vengono incorporate modifiche locali non committate. Un errore di preparazione non
modifica la release attiva.

**L'updater si aggiorna con il rilascio che installa.** Quando l'helper
`cora-host-maintenance` è installato (`docs/HOST_MAINTENANCE.md`), un job `apply`
confronta, prima di fermare Cora, il pacchetto `updater/*.py` del commit candidato
con quello installato. Se differiscono, il job torna `queued` nella fase
`awaiting_updater`, l'helper sostituisce `installed/` con il pacchetto del
candidato (stesse verifiche e ripristino automatico di sempre) e il nuovo updater
riprende lo stesso job. Così un rilascio che richiede un updater più recente viene
sempre installato dall'updater che porta con sé. Il passaggio avviene una sola volta
per job: se l'helper ripristina il pacchetto precedente, l'installazione prosegue
con quello. Senza helper, o con app gestite occupate, il job annota il motivo in
`updater_handoff` e prosegue come prima.

Il codice dell'updater deve quindi restare compatibile con le immagini precedenti
(rollback): per esempio la prova database importa `core.infra.database` con
ripiego su `core.database`.

**Il terminale fa parte del rilascio.** Se lo snapshot Compose dichiara il servizio
`terminal`, la preparazione costruisce anche il target `terminal` e l'installazione
lo sostituisce insieme ad API/web; il rollback lo riporta all'immagine precedente.

**Versioni dei componenti.** `GET /host/components` (bridge autenticato) confronta
api, web, terminale, pacchetto updater e helper host con il commit attivo; la pagina
Aggiornamenti mostra in rosso ogni parte non allineata. L'helper in `/usr/local/lib`
resta fuori dall'aggiornamento automatico per scelta: se risulta non aggiornato va
copiato a mano con sudo (vedi `docs/HOST_MAINTENANCE.md`). Il confronto ignora
formattazione e ordine degli import.

**Anche il checkout host è separato dalla release.** L'installazione di un candidato
aggiorna le immagini e il commit attivo dell'updater, ma un checkout come
`/srv/cora-server-test` può restare indietro. Per eseguire nuovi helper host dalla
checkout, riallinearla esplicitamente solo dopo aver verificato `git status`; non
dedurre la release installata da `git log` del checkout.

Il Programmatore può modificare il codice di Cora, salvare un commit Git locale, preparare immagini Docker e richiederne l'applicazione. L'updater è un servizio **separato sul server Debian**, installato fuori dal repository e da state: continua a lavorare quando Cora si ferma. Non genera proposte, non avvia aggiornamenti periodici del codice e non decide cambiamenti. Può eseguire backup dati periodici solo se abilitati esplicitamente nella configurazione host. Esegue soltanto richieste salvate dal proprietario, incluse richieste già accettate prima di una disconnessione o di un riavvio del servizio.

## Una volta sul server

Richiede Python 3.12+, Git, Docker Engine e Compose v2. Installare prima manualmente la versione di Cora che contiene questo bridge, con il deployment descritto nel [README deploy](../deploy/README.md). Il commit indicato deve essere quello realmente installato. La configurazione base di Compose deve essere già quella approvata, con Cora e il suo database dedicato in funzione.

Dalla radice del checkout fidato:

```sh
python3 -m updater.setup --root /srv/cora-updater --active-commit COMMIT_COMPLETO_INSTALLATO --github-repository Aleselva12/serveria1
```

La directory deve essere nuova e scrivibile dall'utente host che eseguirà il servizio; deve stare fuori da codice e state. L'utente deve avere lo stesso UID del container Cora e accesso a Docker. Il setup conserva una copia Git bare, la configurazione Compose risolta, un token privato e una copia del software updater in installed/. Aggiunge il bridge a deploy.env senza mettere credenziali in Git.

Il listener predefinito è il gateway della rete Docker bridge, raggiungibile tramite host.docker.internal. Per una configurazione diversa usare --listen e --port; mantenere l'accesso limitato alla rete privata dei container. Il telefono non contatta direttamente l'updater: passa dal login Cora e dal normale accesso HTTPS/Tailscale.

Preparare l'unità systemd usando cora-updater.service.example: adattare User e percorsi, installarla in /etc/systemd/system/cora-updater.service e avviarla. Il comando del servizio è:

```sh
cd /srv/cora-updater/installed
python3 -m updater.service --root /srv/cora-updater
```

Poi ricreare API/web dal checkout fidato per caricare i valori nuovi di deploy.env:

```sh
python3 deploy/manage.py up
```

La prima installazione e l'avvio del servizio sono operazioni host: non vengono effettuati automaticamente dal modello. Il backend non riceve socket Docker, credenziali Git o accesso al checkout attivo. Il token del bridge resta nell'ambiente del backend, senza essere restituito al modello o al browser. Per evitare più worker, il servizio usa un lock di processo.

## Accesso GitHub sul server

Con --github-repository owner/repo il servizio usa SSH verso quel solo repository. Configurare una chiave SSH dell'utente systemd autorizzata in lettura/scrittura sulla repository, con host key github.com verificata e presente nel suo known_hosts. Credenziali e chiave restano sul server, fuori da state e codice; non inserirle in chat, deploy.env o nel workspace. Il servizio usa BatchMode: se l'accesso manca il job fallisce senza attendere input. La configurazione può omettere GitHub per un uso soltanto locale.

I nuovi workspace eseguono fetch; quelli esistenti mantengono la loro versione e i cambiamenti. La pubblicazione aggiorna soltanto il branch cora/UUID tramite fast-forward e verifica il commit remoto. Aprire il link restituito per creare/revisionare/integrare la PR in GitHub. Dopo il merge un nuovo workspace recupera main aggiornato. Il ripristino del server non riscrive la cronologia GitHub: per riportare anche main indietro usare una PR di revert. Un'interruzione durante il push può lasciare il commit già pubblicato; ripetere la pubblicazione dello stesso commit è sicuro, mentre un branch divergente viene rifiutato.

## Dal computer o dal telefono

1. Aprire Programma e creare **workspace Git**. Il servizio recupera il branch GitHub configurato (main predefinito). Crea un worktree completo dei sorgenti testuali della versione più avanzata fra branch remoto e versione attiva, purché le cronologie non divergano. In caso di divergenza richiede prima di integrare il branch su GitHub; non scarta modifiche. Il rilascio continua a essere legato alla versione attiva iniziale. Dati, credenziali, link e file binari non sono sorgenti aggiornabili; limiti 6000 file, 1 MB per file e 40 MB complessivi. Il servizio rifiuta il progetto se non può rappresentarlo completamente, senza omettere silenziosamente file versionati.
2. Chiedere la modifica al Copilot. Può intervenire su frontend, backend, grafi agentici, contratti, permessi, tool e automazioni, test e migrazioni. Può anche creare o eliminare file nella copia.
3. Salvare il commit Git e **preparare rilascio**. Immagini API/web vengono costruite dal commit immutabile, con frontend compilato e suite Python isolata senza credenziali o servizi di produzione. Le dipendenze pubbliche possono essere scaricate durante la build; non si usano modelli cloud. Il pulsante **Pubblica branch su GitHub** o il tool programmer_publish_release pubblica il commit verificato in cora/ID_WORKSPACE e restituisce il link per creare una PR. Non effettua force push né merge automatici; pubblicazione e installazione hanno esiti distinti.
4. Quando il job è ready, selezionare quel rilascio e richiederne l'applicazione. La pagina mostra il commit e richiede una conferma esplicita. Dal modello la capability apply_release usa le approvazioni generiche legate al payload esatto. Non c'è applicazione automatica dopo preparazione.
5. Il servizio ferma API/web, attende fino a 330 secondi, salva dump PostgreSQL e archivio state con checksum e prova le migrazioni su una copia temporanea del DB in una rete Docker interna. La copia non vede state o credenziali host e viene eliminata. Servono memoria/spazio per la copia: il profilo di prova ha 2 GB per PostgreSQL e tmpfs da 2 GB.
6. Avvia le immagini candidate senza rebuild/pull, attende healthcheck e controlla HTTP + accesso DB. Solo dopo successo registra la nuova versione attiva. Il frontend va ricaricato; la sessione può proseguire perché il DB è persistente. Durante il riavvio API/web non sono raggiungibili. I job rimangono nel servizio host e la pagina recupera lo stato al ritorno.

Un workspace con una baseline superata deve essere ricreato dalla versione attiva: nessun merge automatico di versioni concorrenti. Si ammette un solo job di aggiornamento per volta; codice nuovo nel workspace dopo il commit non modifica un candidato già preparato.

## Recupero

Se il candidato ha iniziato l'avvio e fallisce, il servizio ripristina database e state dal backup pre-rilascio e avvia gli ID immagine precedenti. Non usa semplicemente un vecchio tag su un database già migrato. I backup devono essere integri; l'archivio viene validato ed estratto separatamente prima di cancellare dati attivi. L'updater conserva config, Git, job e backup fuori da state e non viene sovrascritto dal ripristino.

Un ripristino richiesto dopo un rilascio riuscito riporta **codice e dati** al backup precedente. Prima conserva un altro backup dei dati attuali. È permesso soltanto per il rilascio attualmente attivo e richiede un'altra richiesta/conferma; non è un downgrade senza perdita delle modifiche successive ai dati.

Dopo un arresto improvviso il servizio recupera un'applicazione già richiesta in base alle fasi salvate. Preparazioni interrotte vengono marcate fallite, non rilanciate alla cieca. Un errore di recupero produce recovery_required e blocca nuovi rilasci. Se occorre intervento host: fermare il servizio, correggere Docker/spazio/permessi, consultare last-error.log privato, poi dalla directory installed eseguire:

```sh
python3 -m updater.recover --root /srv/cora-updater --job UUID_DEL_JOB
```

Il lock impedisce di recuperare mentre il servizio è ancora attivo. Riavviare poi il servizio. Non modificare a mano job/manifest per aggirare una verifica. Conservare spazio per backup, estrazione e immagini. Dopo ogni rilascio o ripristino completato l'updater tiene i 5 backup pre-rilascio più recenti (`RELEASE_BACKUP_KEEP`) più quello che servirebbe per ripristinare il rilascio attivo, ed elimina gli altri. La cronologia dei job resta (`backup_valid: false`, `backup_pruned_at`). Git e immagini non vengono puliti automaticamente.

## Identità della release in esecuzione

L'API ricava il commit da `.cora-revision` o dalla configurazione di build. Per gli updater precedenti che preparano i sorgenti con `git archive`, può recuperarlo da `.cora-archive-revision`, valorizzato da Git durante l'esportazione. In un checkout di sviluppo usa `HEAD` soltanto se i file tracciati sono puliti. Quando manca una revisione verificabile, i collaudi non possono essere attribuiti alla release attiva.

## Confini del rilascio

La configurazione host/Compose e il software updater installato restano fidati e separati. Una modifica a compose.yml viene rifiutata durante la preparazione: nuovi mount, porte, altri servizi o modifiche al controllore richiedono una revisione/installazione host distinta. Il normale rilascio può modificare l'intero codice applicativo, comprese architettura agentica e capacità del programmatore, ma non amministra altri servizi NAS né il sistema operativo.

Le migrazioni già applicate restano immutabili: aggiungerne nuove secondo database/migrations/README.md. Il backup riguarda il database dedicato Cora e state, non mount NAS esterni o modelli Ollama. Non eseguire altri processi che scrivano questi dati durante lo snapshot.

Le verifiche di codice e migrazioni non certificano la qualità del modello, la correttezza funzionale di ogni richiesta o l'assenza di errori semantici. Nel workspace di sviluppo Git/HTTP vengono provati realmente; i test unitari delle operazioni Docker/deployment usano simulazioni. È inoltre presente `updater/ci_release_rollback.py`, richiamato dalla fixture deployment CI, che prevede release, prova migrazioni su copia, applicazione e rollback Docker reali su installazione sacrificabile; la presenza di questa prova non ne certifica l’esito sul commit attuale. Il ciclo reale va collaudato su un'installazione sacrificabile prima del server personale.

## Verifiche del workspace dal backend Docker

I profili `python_tests`, `typescript` e `frontend_build` usano il bridge host
quando `CORA_UPDATER_URL` è configurato. Il servizio accetta solo ID workspace,
profilo predefinito e impronta del contenuto, mai comandi, immagini o percorsi
scelti dal browser/modello. Verifica l'impronta, copia i sorgenti fuori dallo
state montato nell'API e avvia un container senza rete, senza privilegi e con
sorgenti in sola lettura. Il controllo restituisce l'esito solo dopo la rimozione
del container. Non può sovrapporsi a un job di rilascio già accettato.

Dal checkout fidato, prima del collaudo:

```sh
docker build -f programmer_agent/checks.Dockerfile -t cora-programmer-checks:local .
docker build -f programmer_agent/frontend-checks.Dockerfile -t cora-programmer-frontend:local .
```

Ricostruire l'immagine frontend dopo modifiche a package.json/package-lock.json.
Il servizio non scarica automaticamente immagini durante i controlli. Il tempo
massimo del container è 120 secondi (60 predefiniti); se l'API viene interrotta
il controllo host già accettato termina entro il proprio limite, mentre il run
API interrotto non registra un successo. In assenza del bridge, Docker locale
rimane disponibile per lo sviluppo; il container API base non lo contiene.

Per una nuova installazione che usa override, passarli nello stesso ordine:

```sh
python3 -m updater.setup --root /srv/cora-updater --active-commit COMMIT_COMPLETO_INSTALLATO --github-repository Aleselva12/serveria1 --compose-file compose.server-test.yml --compose-file compose.local.yml
```

Omettere gli override non usati. La configurazione risultante viene congelata
nel servizio host e non viene modificata dal modello.

Per un updater **già installato**, fermare il servizio, conservare una copia
della directory `installed/updater` e copiarvi il pacchetto `updater/` del nuovo
checkout fidato, quindi riavviare il servizio. Non rieseguire il setup sulla
directory esistente e non sovrascrivere token, configurazione, Git, job o backup.
Questa installazione host richiede l'operatore. Se cambia Compose, revisionare
anche la configurazione host congelata prima dei rilasci successivi.

## Backup dati cifrati opzionali

`updater/data_backups.py` implementa un percorso distinto dai backup pre-rilascio: configurazione host `data_backups`, abilitazione esplicita, destinazione, destinatario age e retention. L’intervallo predefinito è 86400 secondi, minimo 3600; il ciclo attende che non ci siano job di rilascio/recupero in corso. Con `hour` (0–23, Europe/Rome) il backup parte una volta per notte nella finestra di 3 ore che inizia a quell'ora; se il server è rimasto spento per tutta la finestra, recupera appena l'ultimo tentativo ha 36 ore. Anche il primo backup dopo l'attivazione parte subito. Richiede age sull’host. Non abilitarlo soltanto aggiungendo una variabile nel frontend.

Per un NAS o un volume esterno aggiungere esplicitamente `"required_mount": {"target": "/mnt/cora-nas", "source": "//nas/backup"}` alla configurazione `data_backups` (esempio, non valori reali), con `destination` uguale a quel mountpoint o a una sua sottocartella. Individuare prima target e source effettivi dall'host con `findmnt -T /mnt/cora-nas -no TARGET,SOURCE`. È necessario `findmnt` (util-linux). Il controllo fallisce prima di creare la destinazione o fermare i servizi se il mount manca, appartiene a una sorgente diversa o non è verificabile. Il controllo viene ripetuto prima della cifratura, della conferma e della retention; non sostituisce un mount stabile e un ripristino di prova. Per questa modalità lo staging in chiaro è locale e privato nella directory dell'updater, quindi verificare lo spazio disponibile lì. Senza `required_mount` il comportamento locale rimane invariato e non costituisce prova di una copia su un dispositivo indipendente. Non abilitare la modalità esterna senza verificare anche proprietario, permessi, tipo di filesystem e capacità di ripristino.

Il backup ferma API e web durante la copia del database, dello stato e dei file privati configurati. Riavvia e verifica i servizi prima di calcolare i checksum e cifrare le copie temporanee. Produce `data.tar.age` più indicatore di completamento. La retention viene applicata dopo successo e riavvio sano e non elimina i backup di release/rollback. I file temporanei decifrati e i backup pre-rilascio restano dati privati: cifrare un archivio non rende pubblicabili gli altri.

`unpack` decifra/verifica in una directory nuova, non ripristina automaticamente dati live. `updater/ci_release_rollback.py` prevede anche cifratura/decifratura e restore DB isolato. Non è attestato un backup periodico attivo o un restore riuscito sul server personale. La configurazione installata del servizio host può differire da questo checkout; aggiornarla richiede l’operatore e una revisione separata.

Audit 25 ottobre: setup/engine/service/check_runner/data_backups e chiamanti API/UI confrontati; nessun job reale inviato. [Prove e residui](../docs/README_AUDIT_20261025.md). Il bridge per applicazioni gestite è documentato in [MANAGED_APPS](../docs/MANAGED_APPS.md): la repository esterna e i suoi dati non rientrano in questo audit.


## Diagnostica host M2 / R4.1

Il bridge privato espone anche `GET /host/diagnostics`, accessibile soltanto con
lo stesso token interno dell'updater. L'endpoint è intenzionalmente read-only e
con allowlist fissa: identifica Debian, controlla coerenza UID/GID dell'updater e
permessi dei suoi file privati, esegue `dpkg --audit`, una simulazione
`apt-get -s upgrade` e `systemctl show` esclusivamente per
`cora-updater.service` e `ssh.service`.

Non esegue `apt update`, installazioni, restart/stop/start, login SSH, shell
arbitraria o lettura dei contenuti del journal. I tre check T11
`debian_host_e2e`, `systemd_host_e2e` e `host_admin_e2e` consumano questa
istantanea e registrano commit/ambiente tramite il normale runner di verifica.

Poiché il software updater installato è separato dalla release API/web, una
release Cora che contiene questi check non rende automaticamente disponibile il
nuovo endpoint host: prima del collaudo M2 bisogna aggiornare in modo esplicito
`/srv/cora-updater/installed` e riavviare il solo servizio updater secondo la
procedura amministrativa approvata. Finché l'endpoint non è disponibile i check
ritornano `unknown`, mai `pass`.


## Google Calendar Service Account (snapshot host)

Il collegamento Calendar tramite Service Account puo essere mantenuto in un override Compose al setup o riconciliato nello snapshot host dell'updater esistente. Gli aggiornamenti e i rollback ordinari riutilizzano `compose.json`, senza rileggere il `deploy.env` della checkout. **Non sovrascrivere manualmente lo snapshot ne includere la chiave JSON nella repository.** La procedura host, le verifiche, le condizioni di sicurezza e il ripristino sono descritti in [Google Calendar Service Account](../docs/GOOGLE_CALENDAR_SERVICE_ACCOUNT.md#updater-persistente-server-debian-gia-installato).

### Pagina Aggiornamenti V2

- La panoramica distingue il commit attivo, l'allineamento dei componenti a quel commit e il confronto con GitHub. Conserva le operazioni e le conferme esistenti.
- L'inventario confronta le dipendenze dirette del frontend risolte da `frontend/package-lock.json` e i pacchetti del runtime API risolti da `requirements-deploy.lock`. Disponibile indica la versione del commit GitHub confrontato. I registry pubblici, i tag delle immagini e le dipendenze del worker Windows sono fuori da questo inventario.
- Dopo un'installazione Debian completata, i passaggi minor e major vengono registrati nel job di installazione esistente. La chiave include ecosistema, libreria e versioni. Archiviazione e deduplicazione rileggono i job persistenti anche oltre il limite dello storico visibile. I job precedenti alla V2 privi dei dati sulle dipendenze non generano topic retroattivi.
- La sintesi è disattivata per impostazione predefinita. Impostare `CORA_MODEL_UPDATE_DIAGNOSTICS` nell'ambiente API per assegnarle un piccolo modello già installato nell'Ollama di Cora. Usa la risoluzione dei modelli e il client esistenti con un ruolo dedicato. La sintesi parte in background quando la pagina incontra un errore senza analisi. Il modello riceve solo etichette determinate da segnali nel log e non dispone di strumenti. Lo stato e il testo sono salvati nel job. Un'interruzione dell'API dopo la presa in carico può lasciare «Analisi richiesta» nello storico. «Ripeti analisi» permette di ripartire esplicitamente.
- Lo storico mostra i dettagli tecnici disponibili nel job. Il log grezzo prodotto dai comandi resta privato sull'host nel file già esistente `last-error.log` e, in caso di errore diretto di un comando del job, in `jobs/<id>/error.log`. La sintesi non modifica questi log.
- Un updater host precedente può non servire l'inventario o i topic. La pagina indica che i dati non sono disponibili e continua a mostrare le operazioni esistenti. Windows continua a supportare il flusso di preparazione separato.

## Pubblicazione selettiva della versione installata

Chi prepara una modifica con qualsiasi assistente deve registrarla in Git, collaudarla e installarla tramite l'updater con il suo commit effettivo. Il confronto usa il commit attivo nel repository dell'updater. Le modifiche non registrate, le directory del server e i volumi di dati non vengono acquisiti.

In Aggiornamenti → Invia modifiche a GitHub scegliere **Controlla i file da pubblicare**. Aprire le differenze, controllare che non contengano dati personali, selezionare i file e confermare. Il filtro automatico limita i tipi di sorgente, esclude configurazioni e possibili credenziali e blocca i file cambiati anche a monte. Una personalizzazione espressa come normale codice potrebbe sfuggire al filtro. Non selezionarla.

Il servizio ricontrolla la selezione e crea un commit pulito sul ramo principale come genitore, pubblicandolo esclusivamente su un nuovo ramo cora/source-*. La cronologia privata resta locale. In caso di risposta persa ripetere la stessa selezione per recuperare il link. Controllare i test della PR prima di integrare. Dopo il merge installare il commit pubblico verificato per riallineare eventuali storie divergenti. I rilasci del Programmatore mantengono il flusso separato con verifica anche dei commit intermedi.
