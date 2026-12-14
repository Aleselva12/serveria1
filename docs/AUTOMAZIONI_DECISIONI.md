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
