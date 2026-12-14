# Automazioni · decisioni e verifiche del prodotto

## Prima versione operativa

- Raccolte Personali e Aziendali scelte nel nodo di avvio. Le bozze preesistenti senza area restano personali. L'area è organizzativa, non un'autorizzazione. Livelli deterministico, assistito, agentico, con classificazione indicativa modificabile. L'origine umana o IA non determina l'area.
- Sistema in sola lettura mostra esecutore, orario del riepilogo e registro delle consegne. Gli orari di esecuzione usano CORA_TIMEZONE. Le mail usano Europe/Rome. Recupero delle partenze configurabile da 1 a 720 minuti, predefinito 10. Il cambio primaverile sposta l'ora mancante in avanti, in autunno vale la prima occorrenza.
- Riepilogo automatico di ieri per entrambi gli account. Finestra standard 03–04, massimo tre tentativi. Ultimo esito notturno separato da latest.json. Dalle 08:00, avviso in Cora con invio push per quattro ore, anche a seguito di riavvio. Gli avvisi non includono il contenuto mail. Un riepilogo manuale mantiene l'avviso immediato. Se il server salta completamente la finestra notturna non esiste un nuovo riepilogo da consegnare.
- Eventi mail.ready (completo o vuoto) e mail.problem (errore o parziale) sull'ultimo esito notturno osservato. Un avvio per evento e bozza al giorno, rispettando giorni e ritardo. Nessun recupero di eventi antecedenti al salvataggio. Si riferiscono alla preparazione, non alle 08:00. Usare un promemoria per differire l'avviso. Evitare una seconda push identica all'avviso integrato.
- Priorità tra automazioni in coda, senza prelazione. Ripresa facoltativa una volta per prove o flussi senza tool. Le azioni live incerte richiedono verifica. La copia di un flusso nasce disattivata.
- Risultato salva sempre i valori nello storico. Può avvisare in Cora o anche tramite Web Push. Titolo del nodo visibile sul dispositivo, evitare dati sensibili. Nessun worker richiesto. Destinazione singola vincolante o tutte le sottoscrizioni attive al primo invio. Se non ce ne sono, attesa fino a scadenza. Quattro tentativi per dispositivo con intervalli di 30, 60 e 120 secondi. Dopo interruzione, prenotazione rilasciata in tre minuti. Possibile ripetizione se il processo muore dopo l'invio e prima della conferma locale, tag stabile. Accettata non significa letta. Promemoria e risultati scadono per la push dopo un'ora. Il registro in Cora rimane. Nessuna modifica alle notifiche calendario o salute.
- Aggiornamento con backup PostgreSQL prima della migrazione 0016. Collaudo reale su due browser registrati, verificando uno alla volta, poi tutti, un dispositivo disabilitato, riavvio alle 07:55, orari e assenza di contenuti email nella push. Non lanciare i test con database usa e getta sull'istanza reale.

## Registro delle scelte per la fase frontend dedicata

- Aprire sulla raccolta, con ricerca e gruppi richiudibili. Evitare di mostrare catalogo, impostazioni, log e mappa contemporaneamente. Nuova automazione da frase come accesso principale accanto a editor e ricette. Mostrare una bozza simulabile prima di attivarla. Stesse regole per i permessi dell'editor.
- Sistema separato con backup, verifiche e manutenzione memoria. Evidenziare le funzioni protette e il motivo del blocco. Distinguere stato configurato, stato osservato e ultima riuscita.
- Una frase per blocco, verbo e oggetto. Titolo completo e impostazioni nell'ispettore. Testare duplicati di ID, doppio clic, punti di connessione, layout con rami paralleli, zoom, riapertura di bozze, cambio tra versioni storiche e schermi piccoli. Non cancellare nodi omonimi validi.
- Mostrare nella scheda della singola automazione priorità, recupero, orari, risorse, scadenza, tentativi e possibilità di sospensione. Separare esito del lavoro, consegna per dispositivo e lettura. Il nome è modificabile in Impostazioni → Notifiche. Mostrare il fuso del server anche quando il telefono è all'estero.
- Dal registro aprire l'esatta versione eseguita, con confronto e ripresa controllata. Per i futuri eventi generali usare identificativo persistente, origine, deduplicazione e limiti alle catene. Nessun ciclo di automazioni attivato da sé.
- Per la memoria creare proposte con fonte, identificativo esecuzione, data, ambito, conflitti, revisione e revoca. Non promuovere in automatico conclusioni di un modello a fatti confermati. Nessun effetto reale in simulazione.
- Gli esercizi sono simulazioni locali. Successivamente prevedere anche prove sul vero editor in area isolata, incluse condizioni, orari e scelta del dispositivo. Tenere separati esercizi e flussi attivabili.

## Rifiniture emerse durante la verifica

- Mail → Avviso delle 08:00 permette di scegliere tutti i dispositivi, uno solo o la sola casella di Cora. La scelta vale per gli avvisi del mattino ancora da creare. Riepiloghi manuali e calendario mantengono le proprie regole.
- Il pulsante Prova non deve salvare implicitamente una nuova pianificazione dal vivo. Durante la prova si avvisa se la bozza con modifiche è in modalità live automatica.
- Il riquadro Routine in Home indica l’evento al posto di un orario fittizio. L’editor evita nuovi ingressi duplicati e impedisce di collegare due volte gli stessi punti.

## Eventi e risorse · seconda iterazione

Nel nodo Avvio seleziona Quando e i giorni. La scelta di un evento, di un account o di un flusso di origine riporta la modalità su Prova. Salva e verifica in Storico. L'ora usata per i giorni è quella del server. I due eventi del riepilogo mantengono la regola di un avvio giornaliero. Per le nuove fonti conta ogni singola occorrenza dopo l'ultimo salvataggio, entro il ritardo ammesso.

| Origine | Attivazione | Dati disponibili oltre a input.event.type, id e at |
|---|---|---|
| Gmail | Messaggio ancora nella posta in arrivo al controllo | account a/b, message_id. Nessun testo o mittente |
| Libreria IA | Importazione o caricamento completati dagli endpoint di copia | path relativo. Nessun monitor generale di Nextcloud |
| Chat | Allegato caricato o richiesta della conversazione conclusa / fallita | Per la richiesta, record_id della conversazione e status |
| Audio | Registrazione creata o trascrizione conclusa | Per la trascrizione, record_id audio e status |
| Flussi | Esito reale del flusso selezionato | status. Escluse prove e cancellazioni. Massimo cinque flussi nella catena, nessun ritorno su un antenato |
| Server | Nuovo avviso di salute, perdita/ripresa Ollama, GPU che torna sotto il 15% con 4 GiB liberi | Per le transizioni servono stato opposto e due conferme consecutive, intervallo massimo 45 secondi |

Esempio per una condizione sul nodo successivo: {{input.event.account}} uguale ad a. I dati sono valori di ingresso, non autorizzazioni. Non inserire stringhe provenienti da documenti in comandi. Le azioni già soggette ad approvazione continuano a seguire le proprie regole. Il pulsante manuale non fabbrica un evento. Per il test con dati reali scegliere avvio automatico in modalità Prova.

Il pianificatore rilegge le fonti ogni 30 secondi e ammette un evento alla volta per bozza. Una bozza occupata non impedisce l'avvio di un'altra. Gli eventi ancora in sospeso scadono alla fine del recupero, anche con arretrato. Un identificativo deterministico lega ogni evento e bozza al file della sua esecuzione. Conservare questi file, anche nel ripristino. Le verifiche sui cicli riguardano il concatenamento esplicito, non reazioni indirette a servizi esterni.

Il controllo Gmail è separato e si attiva solo con flussi abilitati, anche in prova. In Sistema è visibile l’ora e l’esito dell’ultimo controllo di ogni account attivo. Il selettore propone almeno dieci minuti di recupero per Gmail. Ogni 60 secondi consulta fino a 5 pagine di 100 identificativi per account e acquisisce le date di massimo 50 nuove mail utili. Non equivale a una sottoscrizione istantanea. Messaggi rimossi prima del controllo, disservizi o picchi oltre la finestra possono far perdere eventi. Il registro temporaneo di Gmail e delle copie Libreria IA viene ripulito ogni ora oltre 24 ore. Gli input già inclusi nello storico seguono la durata delle esecuzioni. Una copia riuscita resta valida anche se la registrazione dell'evento fallisce.

Nei requisiti di partenza si può scegliere runtime inattivo da due minuti, CPU/RAM sotto soglia oppure GPU disponibile con RAM sotto soglia. Le condizioni vengono controllate quando l'esecutore sceglie il prossimo lavoro automatico. I dati hardware devono essere recenti. Il limite di attesa in coda decorre dall'accodamento ed è separato dalla finestra di recupero degli eventi. Nessuna riserva di hardware, cambio macchina o sospensione di lavori già avviati.

Decisioni per il frontend dedicato
- Affiancare allo storico la provenienza navigabile e il motivo del mancato avvio. Mostrare separatamente ultimo controllo della fonte, ultima occorrenza, attesa in coda e limite residuo.
- Suggerire dati disponibili in base alla fonte con un selettore tipizzato, senza chiedere di scrivere riferimenti a mano. Simulare eventi con esempi locali.
- Mostrare il rischio di reazioni indirette tra flussi e servizi e prevedere una pausa rapida. Non consentire la promozione automatica di risultati IA a memoria approvata.

## Cronologia e memoria

In Attività e Gestione Memoria apri **Cronologia e proposte di memoria**. Il filtro unisce esecuzioni degli agenti e automazioni per data di creazione, con pagine di 20. Il registro letterale legge la copia del flusso salvata all'avvio e gli stati registrati nei nodi. È uno storico per esecuzione, non una registrazione di ogni transizione. Le consegne mostrano lo stato disponibile al momento della lettura, anche per avvisi condivisi. Il resoconto rielaborato è una proiezione deterministica di esito, risultati, conteggi, errori e consegne. Nessuna chiamata a un modello e nessuna deduzione sul motivo di un errore sconosciuto.

Nel nodo Risultato scegli **Proponi una memoria**, scegli esplicitamente personale o aziendale e indica un testo breve con campi puntuali, ad esempio “Colore preferito per il telo {{input.colore}}”. Evita dati sensibili. La proposta viene conservata nello storico. Solo un flusso reale riuscito con nodo eseguito entra in **Proposte da verificare**. Apri la fonte, controlla il contenuto e scegli Approva e salva o Scarta. Un testo sbagliato va scartato e corretto all'origine.

- La decisione riguarda un singolo nodo di una singola esecuzione. La migrazione 0018 registra la decisione e collega la scheda nella stessa transazione. Prima del rilascio salvare PostgreSQL e il volume di stato delle automazioni insieme.
- Una scheda approvata nasce come deduzione. Testi uguali dopo normalizzazione di maiuscole e spazi condividono la chiave automatica nell'ambito. In caso di conflitto controllare la scheda già presente e scartare il duplicato. Nessuna fusione semantica. Archiviare la scheda in Gestione Memoria per toglierla dal recupero. Il rifiuto lascia intatto lo storico.
- Il supervisore vede soltanto schede valide nell'ambito configurato da CORA_MEMORY_SCOPE e nei suoi antenati. Con global non vede le schede personale o aziendale. La fonte automatica per gli agenti espone solo il testo corrente approvato e la provenienza. Il registro completo resta al proprietario.
- Per la revisione grafica mantenere separati esito, consegna e lettura. Mostrare una sola riga per esecuzione, titolo corto, badge per proposte aperte e dettagli su richiesta. Aggiungere nel pannello del nodo una scelta guidata dei campi, con anteprima e confronto fra proposta e schede simili. Evitare di mostrare contenuti in Home o nelle notifiche.
