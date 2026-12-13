import json
import re
import sys
import unittest
from pathlib import Path

from core.additional_verifications import REGRESSIONS
from core.health_catalog import CATALOG
from core.verify.tree_verification_suites import SUITES


class TreeVerificationSuiteTests(unittest.TestCase):
    def test_catalog_runner_mapping_and_scope_agree(self):
        root = Path(__file__).resolve().parents[1]
        nodes = {n["id"]: n for n in json.loads((root/"frontend/src/tree/cora-plan.snapshot.json").read_text(encoding="utf-8"))["nodes"]}
        model = (root/"frontend/src/tree/model.ts").read_text(encoding="utf-8")
        pairs = re.findall(r'"([^"\n]+)":\s*\[([^\]]*)\]', model)
        self.assertEqual(len(pairs), len(dict(pairs)), "Duplicate node mappings")
        mapping = {key: json.loads("["+value+"]") for key,value in pairs}
        for key, suite in SUITES.items():
            self.assertEqual(REGRESSIONS[key], suite["tests"])
            self.assertEqual(CATALOG[key]["kind"], "synthetic")
            self.assertEqual(CATALOG[key]["description"], suite["scope"])
            self.assertTrue(suite["tests"])
            for node in suite["nodes"]:
                self.assertIn(node, nodes)
                self.assertNotIn(nodes[node].get("status"), ("planned", "idea"))
                self.assertIn(key, mapping[node])

    def test_every_regression_names_an_existing_test(self):
        # A renamed test must not leave a nightly suite pointing at nothing
        # (it shows up as an import error on the Debian, not as a CI failure).
        # Same import path as deploy/verify_nodes.py, which runs these suites.
        tests_dir = str(Path(__file__).resolve().parent)
        added = tests_dir not in sys.path
        if added:
            sys.path.insert(0, tests_dir)
        self.addCleanup(lambda: added and sys.path.remove(tests_dir))
        loader = unittest.TestLoader()
        for key, names in REGRESSIONS.items():
            for name in names:
                with self.subTest(check=key, test=name):
                    suite = loader.loadTestsFromName(name)
                    failed = [t for t in _flatten(suite) if type(t).__name__ == "_FailedTest"]
                    self.assertFalse(failed, f"{key}: {name} non esiste")


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item
