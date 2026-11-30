# Migrazioni

`database/schema.sql` è il baseline `0001_baseline`. Dall'introduzione del
registro `cora_schema_migrations` il baseline e le migrazioni applicate sono
immutabili: per cambiare schema aggiungere il successivo file numerato, per esempio `0011_nome.sql`.
I file sono ordinati e applicati con checksum SHA-256 in un'unica transazione
protetta da advisory lock PostgreSQL. Un file modificato o una versione presente
nel DB ma assente nel codice interrompe l'avvio.

Sul database esistente la prima installazione riesegue il baseline idempotente
e lo registra. Non ricostruisce eventi storici né ripete azioni applicative.
Successivamente lo schema già applicato viene saltato.

Una migrazione deve contenere soltanto SQL transazionale; non usare `COMMIT`,
`VACUUM` o `CREATE INDEX CONCURRENTLY`. Le modifiche dei dati devono essere
esplicite e revisionabili. Prima di aggiornare creare e verificare un backup.
Un downgrade del codice non è un downgrade del DB: ripristinare il backup su
un target vuoto con la versione corrispondente.

## Inventario corrente della repository

| Versione | Contenuto |
| --- | --- |
| 0001 | Baseline in `../schema.sql` |
| 0002 | Metadati allegati chat, registrazioni audio e condivisioni file |
| 0003 | Storico consultazioni |
| 0004 | Sottoscrizioni notifiche push |
| 0005 | Progetti delle conversazioni |
| 0006 | Proposte di note commerciali Word |
| 0007 | Risultati append-only dei controlli salute/progetto |
| 0008 | Corpus di esempi del router shadow locale |
| 0009 | Esecuzioni dei collaudi una tantum della Roadmap |
| 0010 | Valutazioni delle priorità della Roadmap |
| 0011 | Esito `warn` (funziona con avvisi) nei risultati salute |
| 0012 | Notifiche in-app (Home e pagina Notifiche) e stato degli avvisi salute |
| 0013 | Biblioteca delle schede di memoria (schede e versioni) e indici per il registro delle esecuzioni |

L’esecutore è `core/infra/database.py` dalla radice del repository. Normalizza CRLF in LF prima del checksum; rifiuta versioni duplicate, inserimenti precedenti all’ultima applicata, checksum cambiati e schema più nuovo del codice. Si attiva alla prima connessione che richiede lo schema, non è un comando di deploy separato.

Il test di contratto è `tests/test_database_migration_contract.py`; i test PostgreSQL e il trial updater richiedono istanze sacrificabili. L’[audit del 25 ottobre](../../docs/README_AUDIT_20261025.md) resta una fotografia storica e non prova quali migrazioni siano oggi applicate sul Debian: per quello usare il commit attivo dell'updater e `cora_schema_migrations` sul database reale.
