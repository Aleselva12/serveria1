"""Export an explicitly reviewed source diff, never local commits or the filesystem."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

PATH = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.(?:py|tsx?|jsx?|mjs|css|html|sql)")
PRIVATE = re.compile(
    r"(?i)(?:^|[/_.-])(?:private|personal|owner|local|secrets?|credentials?|tokens?|"
    r"users?|configuration|config|settings|state|logs?|backups?|data|exports?|fixtures|"
    r"archives?|dumps?|uploads?|storage|profiles?|memories|conversations?|sessions?)(?:[/_.-]|$)"
)
SENSITIVE = re.compile(
    r"(?i)-----BEGIN .*PRIVATE KEY|(?:password|passwd|secret|api[_-]?key|token|authorization)"
    r"""["']?\s*[:=]\s*["'][^"'\n]+|bearer\s+[\w.-]{8,}|(?:gh[pousr]_|github_pat_|sk-)[\w-]{8,}"""
    r"|[\w.+-]+@[\w.-]+\.\w+|(?:https?|postgres(?:ql)?|ssh)://[^\s/]+@"
    r"|/(?:home|Users|mnt|volume\d+|srv)/|[a-z]:[\\/]+users[\\/]"
    r"|\b(?:192\.168|10\.\d+|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b"
    r"|[A-Za-z0-9_+/=-]{48,}|[\u202a-\u202e\u2066-\u2069\x00]"
)


def git(engine, *args, index=None, data=None):
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", "--git-dir=" + str(engine.repo), "-c", "core.hooksPath=/dev/null",
         "-c", "user.name=CORA", "-c", "user.email=cora@localhost", *args],
        input=data, capture_output=True, check=True, timeout=30, env=env,
    ).stdout


def changes(engine, base, tip):
    raw = git(engine, "diff", "--raw", "--no-abbrev", "--no-renames", "-z", base, tip)
    fields = raw.split(b"\0")[:-1]
    if len(fields) > 400:
        raise ValueError("Troppe modifiche per la revisione.")
    for head, path in zip(fields[::2], fields[1::2], strict=True):
        old, mode, _, blob, status = head[1:].decode().split()
        yield path.decode(), old, mode, blob, status


def incorporated(engine, active, upstream):
    """A filtered export has new commit IDs. Check every local path and mode."""
    base = engine.git("merge-base", upstream, active)
    if base in (active,upstream):
        return base == active
    try:
        remote = {p:(mode,blob) for p,_,mode,blob,_ in changes(engine,base,upstream)}
        return all(remote.get(p) == (mode,blob) for p,_,mode,blob,_ in changes(engine,base,active))
    except ValueError:
        return False


def review(engine):
    active = engine.current()["commit"]
    upstream = engine.fetch_upstream()
    return inspect_source(engine, active, upstream)


def inspect_source(engine, active, upstream):
    base = engine.git("merge-base", upstream, active)
    collisions = {p:(m,b) for p,_,m,b,_ in changes(engine,base,upstream)} if base != active else {}
    files, excluded, records = [], [], {}
    total = 0
    for path, old, mode, blob, status in changes(engine, base, active):
        if collisions.get(path) == (mode,blob):
            continue
        reason = None
        if not PATH.fullmatch(path) or PRIVATE.search(path) or status not in ("A","M","D") or (
            old not in ("000000","100644","100755") or mode not in ("000000","100644","100755")
        ):
            reason = "Percorso, tipo o configurazione privata"
        elif path in collisions:
            reason = "Modificato anche su GitHub"
        elif status != "D" and int(git(engine, "cat-file", "-s", blob)) > 250000:
            reason = "File troppo grande"
        else:
            diff = git(engine, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                       "--no-color", base, active, "--", path).decode("utf-8")
            if "Binary files " in diff or SENSITIVE.search(diff):
                reason = "Dati potenzialmente sensibili o binari"
            elif len(diff.encode()) + total > 500000:
                reason = "Anteprima troppo grande"
            else:
                total += len(diff.encode())
                files.append(dict(path=path, status=status, diff=diff))
                records[path] = (mode, blob)
        if reason:
            excluded.append(dict(path=path, reason=reason))
    result = dict(active=active, upstream=upstream, files=files, excluded=excluded)
    result["digest"] = hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
    return result, records


def guard_history(engine, commit, upstream):
    # The original programmer path publishes exact commits. Check intermediate
    # snapshots too, including credentials subsequently deleted from the tip.
    history = git(engine, "rev-list", "--parents", "--max-count=51", commit, "^"+upstream)
    lines = history.decode().splitlines()
    if len(lines) > 50:
        raise ValueError("Cronologia troppo lunga. Usa l'anteprima della versione attiva.")
    for line in lines:
        pair = line.split()
        if len(pair) != 2:
            raise ValueError("Cronologia non lineare.")
        tip, parent = pair
        meta = git(engine, "show", "-s", "--format=%ae%n%ce%n%B", tip).decode()
        if SENSITIVE.search(meta) or inspect_source(engine, tip, parent)[0]["excluded"]:
            raise ValueError("Cronologia riservata. Usa l'anteprima della versione attiva.")


def publish(engine, digest, paths):
    with engine.lock:
        info, records = review(engine)
        if (info["digest"] != digest or not isinstance(paths,list) or not paths
                or not all(isinstance(p,str) and p in records for p in paths)
                or len(paths) != len(set(paths))):
            raise ValueError("Selezione non valida o versione cambiata.")
        parent = info["upstream"]
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder)/"index"
            git(engine, "read-tree", parent, index=index)
            entries = "".join(f"{records[p][0]} {records[p][1]}\t{p}\0" for p in sorted(paths))
            git(engine,"update-index","-z","--index-info",index=index,data=entries.encode())
            tree = git(engine,"write-tree",index=index).decode().strip()
        if {c[0] for c in changes(engine, parent, tree)} != set(paths):
            raise ValueError("Anteprima diversa dal risultato.")
        branch = "cora/source-" + tree[:16] + "-" + parent[:10]
        ref = "refs/heads/" + branch
        remote = engine.remote()
        existing = engine.git("ls-remote", remote, ref).split()
        if existing:
            # A lost HTTP response must not create another branch or overwrite changes.
            commit = existing[0]
            if engine.git("show","-s","--format=%T %P",commit) != tree+" "+parent:
                raise ValueError("Ramo remoto cambiato.")
        else:
            commit = git(engine,"commit-tree",tree,"-p",parent,"-m","Reviewed CORA source changes").decode().strip()
            if engine.current()["commit"] != info["active"] or engine.fetch_upstream() != parent:
                raise ValueError("Versione cambiata.")
            engine.git("push","--no-follow-tags",remote,commit+":"+ref)
        if engine.git("ls-remote",remote,ref).split()[:1] != [commit]:
            raise ValueError("Verifica del ramo fallita.")
        url = "https://github.com/" + engine.config["github_repository"] + "/compare/"
        return dict(branch=branch,commit=commit,compare_url=url+quote(engine.config.get("github_branch","main"),safe="")+"..."+branch+"?expand=1")
