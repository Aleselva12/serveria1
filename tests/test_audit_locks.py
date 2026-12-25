import unittest
from unittest.mock import patch

from deploy.audit_locks import ADVISORY, allowed


class AuditTests(unittest.TestCase):
    def test_only_mitigated_finding(self):
        finding = dict(id=ADVISORY, fix_versions=[])
        package = dict(name="Pillow", version="13.0.0", vulns=[finding])
        report = dict(dependencies=[package])
        lock = "requirements-deploy.lock"
        self.assertTrue(allowed(lock, report, 1))
        self.assertFalse(allowed(lock, report, 2))
        self.assertFalse(allowed("terminal_service/requirements.lock", report, 1))
        for obj, change in [
            (finding, dict(id="other")),
            (finding, dict(fix_versions=["13.1.0"])),
            (package, dict(name="other")),
            (package, dict(version="12.0.0")),
            (package, dict(vulns=[finding, finding])),
            (package, dict(skip_reason="missing")),
        ]:
            with patch.dict(obj, change):
                self.assertFalse(allowed(lock, report, 1))

    def test_clean_report_and_fail_closed(self):
        report = dict(dependencies=[dict(name="other", version="1", vulns=[])])
        self.assertTrue(allowed("requirements-dev.lock", report, 0))
        self.assertFalse(allowed("requirements-dev.lock", report, 1))
        self.assertFalse(allowed("requirements-dev.lock", dict(dependencies=[]), 0))
