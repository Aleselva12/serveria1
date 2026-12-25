"""Prepare a checked Windows candidate without replacing the running installation."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field

from core.auth import auth_mode

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "Aleselva12/serveria1"
router = APIRouter(prefix="/api/v1/system/update", tags=["Aggiornamenti"])
LOCK = threading.Lock()
JOB = {"status": "idle"}
LIMIT = 60 * 1024 * 1024
WINDOWS_TESTS = (
    "tests.test_library_workspace", "tests.test_library_preflight", "tests.test_library_routing",
    "tests.test_runtime_models", "tests.test_model_thinking",
    "tests.test_ollama_tool_arguments",
    "tests.test_programmer_loop_context",
    "tests.test_desktop_auth_update", "tests.test_programmer_response_recovery",
    "tests.test_programmer_context", "tests.test_tailscale_auth.TailscaleAuthTests",
    "tests.test_programmer_router", "tests.test_generation_policy", "tests.test_core_protocol",
)


def desktop():
    return auth_mode() == "desktop" and sys.platform == "win32"


def server_url():
    from urllib.parse import urlsplit
    value = os.getenv("CORA_UPDATE_URL", "").strip()
    parsed = urlsplit(value)
    if value and (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password):
        raise HTTPException(503, "CORA_UPDATE_URL deve essere un indirizzo HTTPS senza credenziali.")
    return value


@router.get("")
def status(background: BackgroundTasks = None):
    if desktop():
        with LOCK:
            return {"platform": "windows", **JOB}
    from programmer_agent import releases
    try:
        state = {"platform": "server", **releases.status()}
    except (ValueError, OSError):
        return {"platform": "server", "available": False, "reason": "Updater non raggiungibile", "jobs": []}
    if state.get("available"):
        try:
            state["components"] = releases.request("GET", "/host/components", timeout=20)
        except (ValueError, OSError):
            # Older updaters lack the endpoint: the page says so instead of showing "all fine".
            state["components"] = None
    if state.get("available") and background is not None:
        from core import update_diagnostics
        state["error_analysis_enabled"] = update_diagnostics.enabled()
        if state["error_analysis_enabled"]:
            failed = next((job for job in state.get("jobs", [])
                           if job["status"] in {"failed", "recovery_required"} and not job.get("error_analysis")), None)
            if failed:
                background.add_task(update_diagnostics.analyze, releases, failed)
    return state


DIVERGED = ("La versione attiva sul server e GitHub divergono: invia le modifiche a GitHub, "
            "unisci la pull request con un merge commit e poi aggiorna Cora.")


def github_state(releases):
    """GitHub comparison from the host updater; None when the updater predates it."""
    try:
        return releases.request("GET", "/host/github", timeout=90)
    except ValueError as exc:
        if str(exc) == "Operazione non disponibile.":
            return None
        raise


@router.get("/server/github")
def github_server():
    if desktop():
        raise HTTPException(409, "Questa operazione richiede Debian.")
    from programmer_agent import releases
    try:
        state = github_state(releases)
    except (ValueError, OSError):
        return {"available": False, "reason": "Confronto con GitHub non riuscito: controlla la rete o la chiave SSH del server."}
    if state is None:
        return {"available": False, "reason": "L'updater host è di una versione precedente: il confronto con GitHub sarà disponibile dopo il prossimo aggiornamento."}
    return {"available": True, **state}


@router.post("/server/prepare", status_code=202)
def prepare_server():
    if desktop():
        raise HTTPException(409, "Questa operazione richiede Debian.")
    from programmer_agent import releases
    try:
        state = releases.status()
        if not state.get("available"):
            raise HTTPException(503, "Updater Debian non configurato. Segui updater/README.md.")
        try:
            github = github_state(releases)
        except ValueError:
            github = None  # fetch_source in the updater still refuses divergence
        if github and github.get("state") == "diverged":
            raise HTTPException(409, DIVERGED)
        workspace = releases.create("Aggiornamento Cora dal branch main")
        saved = releases.commit(workspace["id"], "Prepare current main for deployment")
        return releases.request("POST", "/jobs", {"kind": "prepare", "workspace_id": workspace["id"], "commit": saved["commit"]})
    except ValueError as exc:
        raise HTTPException(409, "Richiesta di aggiornamento non valida.") from exc
    except OSError as exc:
        raise HTTPException(503, "Updater Debian non raggiungibile. Controlla il servizio host.") from exc


class ApplyServerRequest(BaseModel):
    release_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    expected_commit: str = Field(pattern=r"^[a-f0-9]{40}$")


@router.post("/server/apply", status_code=202)
def apply_server(data: ApplyServerRequest):
    if desktop():
        raise HTTPException(409, "Questa operazione richiede Debian.")
    from programmer_agent import releases
    try:
        release = releases.request("GET", "/jobs/" + data.release_id)
        if (release.get("kind") != "prepare" or release.get("status") != "ready"
                or release.get("commit") != data.expected_commit):
            raise HTTPException(409, "Rilascio non pronto o commit diverso.")
        return releases.request("POST", "/jobs", {"kind": "apply", "release_id": data.release_id, "commit": data.expected_commit})
    except ValueError as exc:
        raise HTTPException(409, "Richiesta di aggiornamento non valida.") from exc
    except OSError as exc:
        raise HTTPException(503, "Updater Debian non raggiungibile. Controlla il servizio host.") from exc


class ReviewedSource(BaseModel):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    paths: list[str] = Field(min_length=1, max_length=200)


def _source_request(method, data=None):
    if desktop():
        raise HTTPException(409, "Questa operazione richiede Debian.")
    from programmer_agent import releases
    try:
        return releases.request(method, "/host/source-review", data, timeout=180)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "Verifica l'updater e rigenera l'anteprima prima di riprovare.") from exc


@router.get("/server/source-review")
def review_active_source():
    return _source_request("GET")


@router.post("/server/source-review")
def publish_active_source(data: ReviewedSource):
    return _source_request("POST", data.model_dump())


@router.post("/server/publish", status_code=202)
def publish_server(data: ApplyServerRequest):
    """Push a verified server release to its own GitHub branch (no force, never main)."""
    if desktop():
        raise HTTPException(409, "Questa operazione richiede Debian.")
    from programmer_agent import releases
    try:
        release = releases.request("GET", "/jobs/" + data.release_id)
        if (release.get("kind") != "prepare" or release.get("status") not in {"ready", "applied", "rolled_back"}
                or release.get("commit") != data.expected_commit):
            raise HTTPException(409, "Pubblica solo rilasci verificati con il commit atteso.")
        return releases.request("POST", "/jobs", {"kind": "publish", "release_id": data.release_id, "commit": data.expected_commit})
    except ValueError as exc:
        raise HTTPException(409, "Pubblicazione non accettata: " + str(exc)[:200]) from exc
    except OSError as exc:
        raise HTTPException(503, "Updater Debian non raggiungibile. Controlla il servizio host.") from exc



def update_metadata(method, path, data=None):
    if desktop():
        raise HTTPException(409, "Disponibile sull’updater Debian.")
    from programmer_agent import releases
    try:
        return releases.request(method, path, data, timeout=15)
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "Dati non disponibili dal servizio updater.") from exc


@router.get("/server/dependencies")
def dependencies(commit: str = ""):
    if commit and not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise HTTPException(422, "Commit non valido.")
    return update_metadata("GET", "/host/dependencies/" + (commit or "installed"))


@router.get("/server/dependency-topics")
def dependency_topics():
    return update_metadata("GET", "/host/dependency-topics")


@router.post("/server/dependency-topics/{identifier}")
def discuss_dependency(identifier: str):
    if not re.fullmatch(r"[a-f0-9]{64}", identifier):
        raise HTTPException(422, "Identificativo non valido.")
    return update_metadata("POST", "/host/dependency-topics/" + identifier, {})


@router.post("/server/error-analysis/{identifier}", status_code=202)
def retry_error_analysis(identifier: str, background: BackgroundTasks):
    from core import update_diagnostics
    from programmer_agent import releases
    if not re.fullmatch(r"[a-f0-9-]{36}", identifier):
        raise HTTPException(422, "Identificativo non valido.")
    job = update_metadata("GET", "/jobs/" + identifier)
    if job["status"] not in {"failed", "recovery_required"} or not update_diagnostics.enabled():
        raise HTTPException(409, "Analisi non disponibile.")
    background.add_task(update_diagnostics.analyze, releases, job, True)
    return {"queued": True}


def extract_candidate(data, destination):
    """Reject traversal, links, duplicate names and decompression bombs before writing."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 10000 or sum(x.file_size for x in entries) > 200 * 1024 * 1024:
            raise ValueError("Archivio oltre i limiti.")
        names = set()
        for entry in entries:
            parts = PurePosixPath(entry.filename).parts
            if (not parts or entry.filename.startswith("/") or "\\" in entry.filename
                    or any(p in {".", ".."} or ":" in p or p.endswith((".", " "))
                           or p.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1,10)], *[f"LPT{i}" for i in range(1,10)]}
                           for p in parts)
                    or ((entry.external_attr >> 16) & 0o170000) == 0o120000):
                raise ValueError("Percorso archivio non valido.")
            relative = Path(*parts[1:])
            if len(parts) == 1:
                continue
            # Only source is accepted. Upstream archives cannot supply local state.
            if parts[1] in {"data", "state", ".venv", "node_modules", ".env", ".git"}:
                raise ValueError("Stato privato presente nell'archivio.")
            key = str(relative).casefold()
            if key in names:
                raise ValueError("Percorso duplicato nell'archivio.")
            names.add(key)
        for entry in entries:
            parts = PurePosixPath(entry.filename).parts[1:]
            if not parts:
                continue
            target = destination.joinpath(*parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
    if not all((destination / p).is_file() for p in ("AVVIO.cmd", "requirements-test.txt", "frontend/package-lock.json")):
        raise ValueError("Archivio Cora incompleto.")


def download(url):
    with urlopen(Request(url, headers={"User-Agent": "Cora-updater"}), timeout=30) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Download oltre i limiti.")
    return data


def check(command, cwd, environment):
    result = subprocess.run(command, cwd=cwd, env=environment, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=900, check=False)
    with (cwd / "update-checks.log").open("ab") as stream:
        stream.write(result.stdout)
    if result.returncode:
        raise ValueError("Controllo candidato fallito.")


def prepare():
    candidate = None
    phase = "download"
    try:
        commit = json.loads(download(f"https://api.github.com/repos/{REPOSITORY}/commits/main"))["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("Commit non valido.")
        import tempfile
        parent = ROOT.parent / (ROOT.name + "-updates")
        parent.mkdir(exist_ok=True)
        candidate = Path(tempfile.mkdtemp(prefix=commit[:12] + "-", dir=parent))
        extract_candidate(download(f"https://codeload.github.com/{REPOSITORY}/zip/{commit}"), candidate)
        phase = "tests"
        environment = {k:v for k,v in os.environ.items() if not k.startswith(("CORA_", "PG", "OLLAMA_"))}
        environment.update(CORA_DATABASE_URL="", CORA_AUTH_MODE="password")
        # Tests use the running installation's interpreter; no production database or state.
        check([sys.executable, "-m", "unittest", *WINDOWS_TESTS], candidate, environment)
        npm = shutil.which("npm.cmd")
        if not npm:
            raise ValueError("Node.js/npm non disponibile.")
        for args in (("ci", "--include=dev"), ("test",), ("run", "build")):
            check([npm, *args], candidate / "frontend", environment)
        phase = "ready"
        # State stays at its original path. The owner switches only after stopping Cora
        # and backing up PostgreSQL; never activate code from a background HTTP worker.
        def quote(p):
            return "'" + str(p).replace("'", "''") + "'"
        script = "$ErrorActionPreference = 'Stop'\n"
        script += "if (Get-NetTCPConnection -LocalPort 8000,5173 -State Listen -ErrorAction SilentlyContinue) { throw 'Chiudi Cora prima di continuare.' }\n"
        script += f"Copy-Item -LiteralPath {quote(ROOT / '.env')} -Destination {quote(candidate / '.env')}\n"
        script += f"New-Item -ItemType Junction -Path {quote(candidate / 'data')} -Target {quote(ROOT / 'data')} | Out-Null\n"
        script += f"& {quote(candidate / 'AVVIO.ps1')}\n"
        (candidate / "ATTIVA.ps1").write_text(script, encoding="utf-8-sig")
        with LOCK:
            JOB.update(status="ready", commit=commit, directory=str(candidate), phase=phase)
    except Exception as error:
        with LOCK:
            JOB.update(status="failed", phase=phase, error_type=type(error).__name__,
                       directory=str(candidate) if candidate else "")


@router.post("/prepare", status_code=202)
def start():
    if not desktop():
        raise HTTPException(409, "Sul server usa il servizio aggiornamenti Debian configurato.")
    with LOCK:
        if JOB["status"] == "running":
            raise HTTPException(409, "Preparazione già in corso: controlla lo stato.")
        JOB.clear()
        JOB.update(status="running")
        threading.Thread(target=prepare, daemon=True).start()
        return dict(JOB)
