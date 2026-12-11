"""Allowlisted host app updater. Runs on the Debian host, not in Cora agents."""
import getpass
import json
import os
import re
import subprocess
import threading
from pathlib import Path

# Every managed app listens only on 127.0.0.1:<port> (plus the Docker gateway for
# Cora's health probe); Tailscale publishes it over HTTPS on the same port.
# Browsers force HTTPS on *.ts.net (HSTS preload), so plain HTTP links never open.

CATALOG = {
    "magazzino-tele": {
        "name": "Magazzino Tele",
        "repository": "https://github.com/Aleselva12/magazzino-tele.git",
        "branch": "master",
        "compose": "deploy/compose.yml",
        "port": 8082,
        # File privati preparati sul Debian prima del primo avvio.
        "required_files": ("deploy/.env", "deploy/init/01-schema.sql"),
    },
    "clienti": {
        "name": "Clienti",
        "repository": "https://github.com/Aleselva12/clienti.git",
        "branch": "main",
        "compose": "deploy/compose.yml",
        "port": 8083,
        # AdHoc in sola lettura e database note: i segreti stanno solo in deploy/.env.
        "required_files": ("deploy/.env",),
    },
}
BUSY = {"running"}

class AppManager:
    def __init__(self, config, state_root=None):
        self.root = Path(config.get("managed_apps_root", "/srv/apps")).resolve()
        self.tailnet_host = str(config.get('managed_apps_tailnet_host') or '').strip().lower().rstrip('.')
        self.lock = threading.Lock()
        self.jobs = {}
        self.enabled = config.get("managed_apps_enabled") is True

    def path(self, key):
        if key not in CATALOG:
            raise ValueError("Applicazione non autorizzata")
        return self.root / key

    def _run(self, command, cwd=None, timeout=300):
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True,
                                timeout=timeout, check=False,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if result.returncode != 0:
            raise RuntimeError("Comando di manutenzione terminato con codice " + str(result.returncode))
        return result.stdout.strip()

    def _compose(self, folder, item, *args, timeout=120):
        return self._run(["docker", "compose", "--env-file", "deploy/.env",
                          "-f", item["compose"], *args], cwd=folder, timeout=timeout)

    @staticmethod
    def _local_url(item):
        return f"http://127.0.0.1:{item['port']}"

    def _https_url(self, item):
        """True when `tailscale serve` already proxies HTTPS <port> to the local app."""
        try:
            data = json.loads(self._run(["tailscale", "serve", "status", "--json"], timeout=8) or "{}")
        except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError):
            return None
        for address, site in (data.get("Web") or {}).items():
            host, _, port = address.rpartition(":")
            if (port == str(item["port"]) and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.ts\.net", host)
                    and (not self.tailnet_host or host == self.tailnet_host)
                    and (site.get("Handlers") or {}).get("/", {}).get("Proxy") == self._local_url(item)):
                return f"https://{address}/"
        return None

    def _https_ready(self, item):
        return bool(self._https_url(item))

    def _ensure_https(self, item):
        """Publish the app over Tailscale HTTPS. Returns a message when it needs the admin."""
        if self._https_ready(item):
            return None
        try:
            self._run(["tailscale", "serve", "--bg", f"--https={item['port']}",
                       self._local_url(item)], timeout=30)
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            pass
        if self._https_ready(item):
            return None
        return ("App attiva ma HTTPS non pubblicato. Una volta sul Debian: "
                f"sudo tailscale set --operator={getpass.getuser()} e poi Aggiorna; "
                f"oppure sudo tailscale serve --bg --https={item['port']} {self._local_url(item)}")

    @staticmethod
    def _configured(folder, item):
        return all((folder / name).is_file() for name in item["required_files"])

    def _status_one(self, key, item):
        folder = self.path(key)
        installed = (folder / ".git").is_dir() and (folder / item["compose"]).is_file()
        configured = installed and self._configured(folder, item)
        commit = None
        running = False
        if installed:
            try:
                commit = self._run(["git", "rev-parse", "--short", "HEAD"], cwd=folder, timeout=8)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                pass
        if configured:
            try:
                ident = self._compose(folder, item, "ps", "-q", "web", timeout=12).strip()
                if ident:
                    status = self._run(["docker", "inspect", "--format", "{{.State.Status}}", ident], timeout=10)
                    health = self._run(["docker", "inspect", "--format",
                                        "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", ident], timeout=10)
                    running = status == "running" and health in ("healthy", "none")
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                pass
        url = self._https_url(item) if running else None
        job = self.jobs.get(key, {"status": "idle"})
        return {"id": key, "name": item["name"], "repository": item["repository"],
                "installed": installed, "configured": configured, "running": running,
                "https": bool(url), "commit": commit, "job": dict(job),
                "url": url}

    def status(self):
        return {"available": self.enabled,
                "apps": [self._status_one(key, item) for key, item in CATALOG.items()]}

    def submit(self, key, action):
        if not self.enabled:
            raise ValueError("Gestione applicazioni non abilitata sul servizio host")
        if action not in {"install", "update"}:
            raise ValueError("Azione non autorizzata")
        self.path(key)
        if not self.lock.acquire(blocking=False):
            raise ValueError("Un'operazione è già in corso")
        self.jobs[key] = {"status": "running", "phase": "queued", "action": action}
        threading.Thread(target=self._work, args=(key, action), daemon=True).start()
        return dict(self.jobs[key])

    def _work(self, key, action):
        item = CATALOG[key]
        folder = self.path(key)
        phase = "checkout"
        try:
            self.jobs[key] = {"status": "running", "phase": phase, "action": action}
            if action == "install":
                if folder.exists():
                    raise ValueError("Directory già presente: usare Aggiorna")
                if not self.root.is_dir() or self.root.is_symlink():
                    raise ValueError("Directory applicazioni non predisposta")
                self._run(["git", "clone", "--single-branch", "--branch",
                           item["branch"], item["repository"], str(folder)], timeout=300)
            else:
                if not (folder / ".git").is_dir():
                    raise ValueError("Sorgenti non installati")
                # Do not overwrite local tracked changes.
                if self._run(["git", "status", "--porcelain"], cwd=folder):
                    raise ValueError("File locali modificati: aggiornamento sospeso")
                self._run(["git", "fetch", "origin", item["branch"]], cwd=folder)
                self._run(["git", "merge", "--ff-only", "FETCH_HEAD"], cwd=folder)
            if not (folder / item["compose"]).is_file():
                raise ValueError("File Compose non presente")
            if not self._configured(folder, item):
                self.jobs[key] = {"status": "needs_configuration", "action": action,
                                  "phase": "setup"}
                return
            phase = "validate"
            self.jobs[key] = {"status": "running", "phase": phase, "action": action}
            self._compose(folder, item, "config", "--quiet")
            phase = "deploy"
            self.jobs[key] = {"status": "running", "phase": phase, "action": action}
            self._compose(folder, item, "up", "-d", "--build", "--wait", timeout=1200)
            phase = "verify"
            self.jobs[key] = {"status": "running", "phase": phase, "action": action}
            # Health means both web healthy AND legacy tables available.
            # This is read-only; schema repair requires an explicit admin command.
            if key == "magazzino-tele":
                self._run(["python3", "deploy/reconcile_schema.py", "--require-complete"],
                          cwd=folder, timeout=90)
            current = self._status_one(key, item)
            if not current["running"]:
                raise RuntimeError("Web non healthy dopo il deployment")
            phase = "https"
            self.jobs[key] = {"status": "running", "phase": phase, "action": action}
            note = self._ensure_https(item)
            self.jobs[key] = {"status": "completed", "phase": "ready", "action": action,
                              **({"message": note} if note else {})}
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as err:
            self.jobs[key] = {"status": "failed", "phase": phase, "action": action,
                              "message": str(err) if isinstance(err, ValueError) else
                              "Problema nel deployment: controllare i log Docker"}
        finally:
            self.lock.release()
