"""Owner-free Italian retrieval benchmark. Run only on a disposable database."""
import json
import os
import statistics
import time
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from uuid import uuid4

from core.context_pages import resolve_context_pages, selected_tool_names
from core.intent_router import enrich

# Synthetic records only. Codes deliberately overlap to detect wrong customer matches.
FACTS = {
    "mare": "Bagno 42 prezzo ombrelloni 85 euro consegna luglio",
    "vento": "Bagno 43 sconto lettini 7 percento colore verde",
    "stella": "Stabilimento Stella acconto bonifico trenta giorni",
    "torre": "Hotel Torre consegna giugno tessuto rigato",
    "p40": "Tesla P40 raffreddamento ventola dedicata",
    "nas": "Archivio NAS foto replica notturna",
    "vpn": "Accesso remoto Tailscale rete privata",
    "backup": "Backup database cifratura notturna",
    "pdf": "Preferisco preventivi PDF allegati",
    "video": "Formazione video lunghi podcast",
    "lingua": "Risposte italiano brevi concise",
    "red": "Lido Farfalla colore rosso",
    "blue": "Lido Farfalla colore blu",
    "short": "Hotel Luna pagamento subito",
    "long": "Hotel Luna pagamento differito",
    "old": "Cliente Corallo tariffa precedente",
    "new": "Cliente Corallo tariffa aggiornata",
    "expired": "Listino Tritone estate scaduto",
    "draft": "Proposta Delfino ombrelloni bozza",
}

# None means no lookup, empty string means look up but abstain.
CASES = [
    ("Quale prezzo avevamo concordato col Bagno 42?", "mare"),
    ("Ricordi la consegna del Bagno 42?", "mare"),
    ("Prepara una mail con lo sconto concordato al Bagno 43", "vento"),
    ("Ricordi il colore dei lettini al Bagno 43?", "vento"),
    ("Come avevamo previsto il bonifico per Stella?", "stella"),
    ("Riprendi dalla memoria l'acconto dello stabilimento Stella", "stella"),
    ("Ricordi il tessuto scelto da Hotel Torre?", "torre"),
    ("Che condizioni avevamo definito per la consegna a Torre?", "torre"),
    ("Cerca in memoria gli ombrelloni del Bagno 42", "mare"),
    ("Per i lettini del Bagno 43 quanto avevamo stabilito?", "vento"),
    ("Cosa abbiamo deciso sulla Tesla P40?", "p40"),
    ("Ricordi la ventola della P40?", "p40"),
    ("Quale replica avevamo impostato sul NAS?", "nas"),
    ("Ricordi dove mettiamo le foto del NAS?", "nas"),
    ("Come avevamo organizzato l'accesso remoto?", "vpn"),
    ("Recupera dalla memoria il progetto rete privata Tailscale", "vpn"),
    ("Quale cifratura avevamo scelto per il database?", "backup"),
    ("Ricordi la configurazione del backup database?", "backup"),
    ("Qual è la mia preferenza per i preventivi PDF?", "pdf"),
    ("Ricordi come voglio gli allegati dei preventivi?", "pdf"),
    ("Cosa preferisco per la formazione video, ricordi?", "video"),
    ("In memoria ho indicato podcast o video lunghi?", "video"),
    ("Ricordi la lingua delle risposte in italiano?", "lingua"),
    ("La mia preferenza riguarda risposte brevi o lunghe?", "lingua"),
    ("Cosa abbiamo deciso sul colore del Lido Farfalla?", "red blue"),
    ("Ricordi il Lido Farfalla?", "red blue"),
    ("Controlla nella memoria il colore Farfalla", "red blue"),
    ("Ricordi il pagamento per Hotel Luna?", "short long"),
    ("Quale pagamento avevamo concordato per Luna?", "short long"),
    ("Cerca in memoria Hotel Luna", "short long"),
    ("Quale tariffa avevamo concordato con Corallo?", "new"),
    ("Ricordi la tariffa Corallo?", "new"),
    ("Leggi in memoria il listino Tritone", ""),
    ("Ricordi l'estate del Tritone?", ""),
    ("Recupera dalla memoria la proposta Delfino", ""),
    ("Ricordi gli ombrelloni Delfino?", ""),
    ("Quanta memoria RAM è libera?", None),
    ("Riassumi le mail di oggi", None),
    ("Calcola 75 per 11", None),
    ("Domani ho appuntamenti?", None),
    ("Ciao", None),
    ("Senza memoria scrivi una poesia", None),
    ("Che tempo fa a Rimini?", None),
    ("Ricordi il prezzo del Bagno 99?", ""),
    ("Cosa avevamo deciso sul Bagno 144?", ""),
    ("Ricordi il preventivo Aurora?", ""),
    ("Cerca in memoria il progetto Galassia", ""),
    ("Quale indirizzo avevamo per il fornitore Marte?", ""),
    ("Ricordi la password del WiFi del Lido Saturno?", ""),
    ("Ricordi le ferie di ottobre?", ""),
]


def route(query):
    pages, _ = enrich(query, resolve_context_pages(query))
    return "recall_memory_tool" in selected_tool_names(pages)


class RoutingBenchmark(unittest.TestCase):
    def test_50_routes_without_embeddings(self):
        self.assertEqual(len(set(q for q, _ in CASES)), 50)
        with patch("core.intent_router.semantic", return_value=(None,"offline")):
            for query, answer in CASES:
                with self.subTest(query=query):
                    self.assertEqual(route(query), answer is not None)


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
class MemoryBenchmark(unittest.TestCase):
    def test_50_retrievals(self):
        from core.domain import context_memory, memory_library
        from core.infra import database

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        scope = "bench-" + str(uuid4())
        ids, timings = {}, []
        correct = useful = returned = missing = 0
        try:
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, CORA_MEMORY_SCOPE=scope))
                stack.enter_context(patch("core.intent_router.semantic", return_value=(None,"offline")))
                stack.enter_context(patch("core.domain.embeddings.embed_text", return_value=(None,None)))
                for slug, fact in FACTS.items():
                    links = {"new":("old","supersedes"), "blue":("red","contradicts"), "long":("short","contradicts")}
                    relations = []
                    if slug in links:
                        target, kind = links[slug]
                        relations.append({"target_id":ids[target], "kind":kind})
                    card = memory_library.CardCreate(scope=scope, slug=slug, title=fact, description="Fixture",
                        content=fact, state="draft" if slug=="draft" else "approved", kind="note", relations=relations,
                        valid_until="2000-01-01T00:00:00Z" if slug=="expired" else None)
                    ids[slug] = memory_library.save_card(card)["id"]
                refs = {"card:"+str(uid):slug for slug,uid in ids.items()}
                for query, answer in CASES:
                    start = time.perf_counter()
                    rows = context_memory.search(query) if route(query) else []
                    timings.append((time.perf_counter()-start)*1000)
                    expected = set((answer or "").split())
                    found = {refs.get(r["ref"], "other") for r in rows}
                    correct += found == expected
                    useful += len(found & expected)
                    returned += len(rows)
                    missing += len(expected-found)
                    with self.subTest(query=query):
                        self.assertEqual(found, expected)
                        self.assertLessEqual(len(json.dumps(rows,default=str,ensure_ascii=False)),1600)
                        if len(expected)>1:
                            self.assertTrue(all(r.get("warning")=="contradiction" for r in rows))
            print("MEMORY_50", dict(exact=correct, useful=useful, returned=returned, missing=missing,
                  median_ms=round(statistics.median(timings),2), p95_ms=round(sorted(timings)[47],2)))
        finally:
            with database.db_connection() as conn:
                conn.execute("DELETE FROM memory_cards WHERE scope=%s", (scope,))

    def test_capacity_changes_retrieval_not_relevance(self):
        from core.domain import context_memory, memory_library
        from core.infra import database
        from core.runtime import Run, current_run

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        scope = "capacity-" + str(uuid4())
        try:
            for i in range(9):
                title = "Porto prova" if i < 7 else "Fattura estranea"
                memory_library.save_card(memory_library.CardCreate(scope=scope, slug="r"+str(i), title=title,
                    description="Fixture", content=f"Record numero {i}", state="approved", kind="note"))
            for count, expected in [(0,3),(1,4),(2,5),(3,7)]:
                # This benchmark uses a standalone scope. An unknown conversation
                # must never inherit the scope supplied by the environment.
                run = Run(thread_id="")
                run.timings["configuration"] = {"inference_machine":"local","model":"test","context_tokens":16384}
                token = current_run.set(run)
                data = {"devices":[{"freeMiB":12000,"totalMiB":24576}]*count,"ramPercent":30,
                        "models":[{"name":"test","placement":"gpu","context":16384}],"ollama":True}
                try:
                    with (patch.dict(os.environ,CORA_MEMORY_SCOPE=scope,CORA_ADAPTIVE_MEMORY="1"),
                          patch("core.domain.embeddings.embed_text",return_value=(None,None)),
                          patch("core.server_samples.latest",return_value=data)):
                        self.assertIn(scope, context_memory.scopes())
                        results = context_memory.search("Porto prova", limit=10)
                        self.assertEqual(len(results),expected)
                        self.assertTrue(all(r["title"]=="Porto prova" for r in results))
                        run.thread_id = str(uuid4())
                        self.assertNotIn(scope, context_memory.scopes())
                        self.assertFalse(any(r["scope"] == scope for r in
                                             context_memory.search("Porto prova", limit=10)))
                finally:
                    current_run.reset(token)
        finally:
            with database.db_connection() as conn:
                conn.execute("DELETE FROM memory_cards WHERE scope=%s", (scope,))
