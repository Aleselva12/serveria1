# Flusso di lavoro CORA

Per ogni intervento sul codice, partire da origin/main aggiornato su un ramo cora/ dedicato. Conservare le modifiche concorrenti. Includere anche gli interventi di emergenza sul server dopo averli riprodotti in un ambiente pulito.

Il repository è pubblico. Preparare solo percorsi espliciti, leggere il diff completo in staging e verificare anche la cronologia in uscita. Escludere configurazioni locali, credenziali, indirizzi privati, conversazioni, archivi, modelli e dati utente. Usare dati sintetici per i test.

Eseguire git diff --cached --check, Ruff e i test pertinenti. Per il frontend eseguire npm test e npm run build. Dopo la revisione pubblicare il ramo su origin, aprire una PR verso main e verificare i controlli GitHub sul commit esatto. Correggere gli errori senza disattivare le prove. Integrare solo con controlli superati e autorizzazione alla pubblicazione. Verificare che main contenga le modifiche.

Prima di chiudere il lavoro riportare PR, commit, esito dei test e versione effettivamente in produzione. Segnalare ogni scostamento. Mantenere separato il rilascio sul server, con backup e possibilità di ripristino.
