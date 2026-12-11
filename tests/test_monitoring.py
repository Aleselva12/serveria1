import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import monitoring as m
from updater import hardware_telemetry as hardware


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        m._previous = None
        m._history.clear()
        app = FastAPI()
        app.include_router(m.router)
        self.client = TestClient(app)

    def test_immich_without_configuration_has_no_link_or_health_probe(self):
        with patch.dict(m.os.environ, {}, clear=True), patch.object(
            m, "urlopen", side_effect=OSError()
        ) as probes, patch.object(m, "ollama_urlopen", side_effect=OSError()), patch.object(
            m.shutil, "which", return_value=None
        ):
            rows = self.client.get("/api/v1/system/status").json()["services"]
        services = {row["id"]: row for row in rows}
        self.assertEqual(services["immich"]["browserUrl"], "")
        self.assertEqual(services["immich"]["status"], "unknown")
        self.assertNotIn("nextcloud", services)  # removed on 04/12/2026
        probes.assert_not_called()

    def test_explicit_browser_url_is_used(self):
        with patch.dict(m.os.environ, {
            "CORA_SERVICE_IMMICH_BROWSER_URL": " https://photos.example.test/photos ",
        }):
            self.assertEqual(m.service_browser_url("immich"), "https://photos.example.test/photos")

    def test_order_control_browser_url_is_exposed_without_a_health_probe(self):
        url = "https://ordini.example.test/"
        with patch.dict(m.os.environ, {
            "CORA_SERVICE_CONTROLLO_ORDINI_BROWSER_URL": url,
        }, clear=True), patch.object(m, "urlopen") as probes, patch.object(
            m, "ollama_urlopen", side_effect=OSError()
        ), patch.object(m.shutil, "which", return_value=None):
            services = self.client.get("/api/v1/system/status").json()["services"]
        orders = next(row for row in services if row["id"] == "controllo_ordini")
        self.assertEqual(orders["browserUrl"], url)
        self.assertEqual(orders["status"], "unknown")
        probes.assert_not_called()

    def test_blank_browser_url_is_treated_as_unconfigured(self):
        with patch.dict(m.os.environ, {"CORA_SERVICE_IMMICH_BROWSER_URL": "  "}):
            self.assertEqual(m.service_browser_url("immich"), "")

    def test_live_endpoints_without_ollama_or_graph(self):
        response = self.client.get("/api/v1/server/telemetry")
        self.assertEqual(response.status_code, 200)
        first = response.json()
        self.assertIsNone(first["cpu"]["percent"])
        self.assertIsNone(first["network"])
        self.assertGreater(first["disks"][0]["totalBytes"], 0)
        self.assertGreaterEqual(first["ram"]["percent"], 0)
        second = self.client.get("/api/v1/server/telemetry").json()
        self.assertIn("cpuHistory", second)
        self.assertEqual(self.client.get("/api/v1/server/storage").status_code, 200)

    def test_cpu_network_deltas_and_reset_counters(self):
        from collections import namedtuple

        CPU = namedtuple("CPU", "user idle")
        with patch.object(
            m.psutil, "cpu_times", side_effect=[CPU(20, 80), CPU(50, 150), CPU(80, 220)]
        ), patch.object(m.time, "monotonic", side_effect=[10, 12, 14]), patch.object(
            m.psutil, "net_if_stats", return_value={"eth0": NS(isup=True)}
        ), patch.object(
            m.psutil,
            "net_io_counters",
            side_effect=[
                {"eth0": NS(bytes_recv=100, bytes_sent=50)},
                {"eth0": NS(bytes_recv=200, bytes_sent=75)},
                {"eth0": NS(bytes_recv=0, bytes_sent=0)},
            ],
        ), patch.object(
            m, "gpu_metric", return_value=None
        ):
            m.telemetry()
            data = m.telemetry()
            self.assertEqual(data["cpu"]["percent"], 30)
            self.assertEqual(data["network"]["receiveBitsPerSecond"], 400)
            self.assertEqual(data["network"]["transmitBitsPerSecond"], 100)
            self.assertEqual(m.telemetry()["network"]["receiveBitsPerSecond"], 0)

    def test_unknown_power_and_gpu_are_not_zero_load_or_mains(self):
        with patch.object(m.psutil, "sensors_battery", return_value=None):
            self.assertEqual(m.power()["kind"], "unknown")
        with patch.object(m.Path, "glob", return_value=[]), patch.object(
            m.shutil, "which", return_value=None
        ):
            self.assertIsNone(m.gpu_metric()["percent"])

    def test_bridge_supplies_cpu_temperature_and_gpu_at_idle(self):
        gpu = {"label": "Tesla P40", "percent": 0, "temperatureC": 41}
        with patch.dict(m.os.environ, {"CORA_UPDATER_URL": "http://host", "CORA_UPDATER_TOKEN": "test"}), patch.object(
            m, "updater_request", return_value={"cpuTemperatureC": 52.5, "gpu": gpu}
        ) as bridge:
            data = self.client.get("/api/v1/server/telemetry").json()
        bridge.assert_called_once_with("GET", "/host/telemetry", timeout=3)
        self.assertEqual(data["cpu"]["temperatureC"], 52.5)
        self.assertEqual(data["gpu"], gpu)
        self.assertIsNotNone(data["ram"]["percent"])

    def test_old_updater_falls_back_to_local_hardware(self):
        gpu = {"label": "GPU", "percent": None, "temperatureC": None}
        with patch.dict(m.os.environ, {"CORA_UPDATER_URL": "http://host", "CORA_UPDATER_TOKEN": "test"}), patch.object(
            m, "updater_request", side_effect=ValueError("404")
        ), patch.object(
            m, "cpu_temperature", return_value=49
        ), patch.object(m, "gpu_metric", return_value=gpu):
            self.assertEqual(m.hardware_metrics(), (49, gpu))

    def test_cpu_uses_package_temperature_higher_than_other_packages(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            probes = [
                {"name": "coretemp", "temp1_label": "Package id 0", "temp1_input": "54800",
                 "temp2_label": "Core 0", "temp2_input": "58900"},
                {"name": "coretemp", "temp1_label": "Package id 1", "temp1_input": "55700"},
                {"name": "nvme", "temp1_input": "70000"},
            ]
            for index, files in enumerate(probes):
                probe = root / f"hwmon{index}"
                probe.mkdir()
                for name, value in files.items():
                    (probe / name).write_text(value)
            with patch.object(hardware, "Path", return_value=root):
                self.assertEqual(hardware.cpu_temperature(), 55.7)

    def test_nvidia_preserves_each_measurement_when_the_other_is_missing(self):
        with patch.object(hardware.shutil, "which", return_value="nvidia-smi"), patch.object(
            hardware.subprocess, "run"
        ) as probe:
            cases = [
                ("Tesla P40, 0, 41", 0, 41),
                ("Tesla P40, N/A, 41", None, 41),
                ("Tesla P40, 35, N/A", 35, None),
                ("GPU without sensors, N/A, N/A\nTesla P40, 35, 41", 35, 41),
            ]
            for row, usage, temp in cases:
                with self.subTest(row=row):
                    probe.return_value = NS(stdout=row)
                    self.assertEqual(
                        hardware.gpu_metric(),
                        {"label": "Tesla P40", "percent": usage, "temperatureC": temp},
                    )

    def test_failed_mount_does_not_break_other_disks(self):
        with patch.object(
            m.psutil,
            "disk_partitions",
            return_value=[
                NS(device="a", mountpoint="/bad"),
                NS(device="b", mountpoint="/good"),
            ],
        ), patch.object(
            m.psutil,
            "disk_usage",
            side_effect=[PermissionError(), NS(used=10, total=20)],
        ):
            self.assertEqual([d["id"] for d in m.disks()], ["/good"])

    def test_services_unconfigured_and_docker_unhealthy(self):
        output = '{"ID":"1","Names":"test","State":"running","Status":"Up 1 hour (unhealthy)"}\n'
        with patch.dict(
            m.os.environ,
            {
                "CORA_SERVICE_IMMICH_URL": "",
                "CORA_SERVICE_NEXTCLOUD_URL": "",
                "CORA_SERVICE_N8N_URL": "",
            },
        ), patch.object(m, "urlopen", side_effect=OSError()), patch.object(
            # Ollama has its own proxy-free transport: without this patch the test
            # reached the real local Ollama and saw "ready" where it is running.
            m, "ollama_urlopen", side_effect=OSError()
        ), patch.object(
            m.shutil, "which", return_value="/usr/bin/docker"
        ), patch.object(
            m.subprocess, "run", return_value=NS(stdout=output)
        ):
            data = self.client.get("/api/v1/system/status").json()
        states = {s["id"]: s["status"] for s in data["services"]}
        self.assertEqual(states["fastapi"], "ready")
        self.assertEqual(states["ollama"], "offline")
        self.assertEqual(states["immich"], "unknown")
        self.assertEqual(states["docker:1"], "error")

    def test_http_errors_are_not_reported_as_offline(self):
        # HTTPError subclasses OSError, but it confirms that the endpoint replied.
        for code in (401, 503):
            with self.subTest(http_status=code), patch.dict(
                m.os.environ,
                {"CORA_SERVICE_IMMICH_URL": "https://example.invalid/health",
                 "CORA_SERVICE_NEXTCLOUD_URL": "",
                 "CORA_SERVICE_N8N_URL": ""},
            ), patch.object(
                m, "urlopen",
                side_effect=HTTPError("https://example.invalid/health", code, "synthetic", None, None),
            ), patch.object(
                m, "ollama_urlopen",
                side_effect=HTTPError("http://localhost:11434/api/tags", code, "synthetic", None, None),
            ), patch.object(m.shutil, "which", return_value=None):
                services = {row["id"]: row for row in m.service_status()["services"]}
                for name in ("immich", "ollama"):
                    self.assertEqual(services[name]["status"], "error")
                    self.assertIn(str(code), services[name]["detail"])

    def test_docker_permissions_not_reported_as_healthy(self):
        with patch.object(m, "urlopen", side_effect=OSError()), patch.object(
            m, "ollama_urlopen", side_effect=OSError()
        ), patch.object(
            m.shutil, "which", return_value="/usr/bin/docker"
        ), patch.object(m.subprocess, "run", side_effect=PermissionError()):
            data = m.service_status()
        self.assertEqual(
            next(s for s in data["services"] if s["id"] == "docker")["status"],
            "unknown",
        )


if __name__ == "__main__":
    unittest.main()
