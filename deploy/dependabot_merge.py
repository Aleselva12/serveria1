"""Merge one verified Dependabot PR. Run from trusted main, without PR checkout."""

import json
import os
import re
import subprocess

VERIFY = ".github/workflows/verify.yml"
CPU = ".github/workflows/frontend-cpu-compatibility.yml"
JOBS = {
    "syntax",
    "lint",
    "security-audit",
    "personal-terminal",
    "windows-regressions",
    "verify",
    "deployment (api)",
    "deployment (api-audio-cpu)",
    "windows-audio",
}
BOT = "dependabot[bot]"


def api(path, body=None):
    args = ["gh", "api", "repos/" + os.environ["GITHUB_REPOSITORY"] + "/" + path]
    if body is not None:
        args += ["--method", "PUT", "--input", "-"]
    result = subprocess.run(
        args, input=json.dumps(body) if body else None, text=True, capture_output=True, timeout=40, check=True
    )
    return json.loads(result.stdout)


def eligible(pr, repo):
    return (
        pr["user"]["login"] == BOT
        and pr["user"]["id"] == 49699333
        and pr["state"] == "open"
        and not pr["draft"]
        and pr["base"]["ref"] == "main"
        and (pr["head"]["repo"] or {}).get("full_name") == repo
        and pr["head"]["ref"].startswith("dependabot/")
        and re.fullmatch("[0-9a-f]{40}", pr["head"]["sha"]) is not None
    )


def jobs_pass(run, expected, get):
    if run["status"] != "completed" or run["conclusion"] != "success":
        return False
    result = get(f"actions/runs/{run['id']}/jobs?filter=latest&per_page=100")
    jobs = result["jobs"]
    for job in jobs:
        if job["name"] == "security-audit":
            passed = {s["name"] for s in job.get("steps", []) if s["conclusion"] == "success"}
            if not {"Verify Pillow mitigation", "pip-audit (Python lock files)"} <= passed:
                return False
    return (
        result["total_count"] == len(jobs)
        and expected <= {j["name"] for j in jobs}
        and all(
            j["conclusion"] == "success" and all(s["conclusion"] != "failure" for s in j.get("steps", []))
            for j in jobs
        )
    )


def gate(number, repo, get, expected_sha):
    path = f"pulls/{number}"
    pr = get(path)
    if not eligible(pr, repo) or pr["head"]["sha"] != expected_sha or pr["mergeable_state"] != "clean":
        return "PR non idonea o verifiche in corso"
    sha, base = pr["head"]["sha"], pr["base"]["sha"]
    if get(f"compare/{base}...{sha}?per_page=1")["status"] != "ahead":
        return "aggiornare il ramo rispetto a main e ripetere i test"
    commits = get(path + "/commits?per_page=100")
    if (
        not commits
        or len(commits) != pr["commits"]
        or any(
            (c["author"] or {}).get("login") != BOT or not c["commit"]["verification"]["verified"]
            for c in commits
        )
    ):
        return "cronologia non interamente verificata"
    files = get(path + "/files?per_page=100")
    if (
        not files
        or len(files) != pr["changed_files"]
        or any(
            f["status"] != "modified"
            or not re.fullmatch(
                r"requirements[\w-]*\.txt|terminal_service/requirements\.in|Dockerfile|frontend/package(-lock)?\.json",
                f["filename"],
            )
            for f in files
        )
    ):
        return "file che richiedono revisione manuale"
    required = {VERIFY: JOBS}
    if any(f["filename"].startswith("frontend/") for f in files):
        required[CPU] = {"sandybridge-build"}
    result = get(f"actions/runs?event=pull_request&head_sha={sha}&per_page=100")
    if result["total_count"] != len(result["workflow_runs"]):
        return "elenco workflow incompleto"
    for workflow, expected in required.items():
        runs = [
            r
            for r in result["workflow_runs"]
            if r["path"] == workflow
            and r["head_sha"] == sha
            and r["head_branch"] == pr["head"]["ref"]
            and r["head_repository"]["full_name"] == repo
            and r["event"] == "pull_request"
        ]
        if not runs or not jobs_pass(max(runs, key=lambda r: r["id"]), expected, get):
            return "controlli mancanti o non superati in " + workflow
    checks = get(f"commits/{sha}/check-runs?filter=latest&per_page=100")
    if checks["total_count"] != len(checks["check_runs"]) or any(
        c["conclusion"] != "success" and (c["name"], c["conclusion"]) != ("Graphify", "neutral")
        for c in checks["check_runs"]
    ):
        return "altri controlli non superati"
    status = get(f"commits/{sha}/status")
    if status["total_count"] and status["state"] != "success":
        return "stato esterno non positivo"
    latest = get(path)
    if (
        not eligible(latest, repo)
        or latest["head"]["sha"] != sha
        or latest["base"]["sha"] != base
        or latest["mergeable_state"] != "clean"
        or get("commits/main")["sha"] != base
    ):
        return "PR o main cambiati durante la verifica"
    return None


def main(request=api):
    repo = os.environ["GITHUB_REPOSITORY"]
    for item in request("pulls?state=open&base=main&per_page=100"):
        if not eligible(item, repo):
            continue
        number = int(item["number"])
        reason = gate(number, repo, request, item["head"]["sha"])
        if reason:
            print(f"PR #{number} in attesa, {reason}")
            continue
        result = request(f"pulls/{number}/merge", {"sha": item["head"]["sha"], "merge_method": "merge"})
        if not result.get("merged"):
            raise RuntimeError("Merge non confermato")
        print(f"PR #{number} integrata")
        return
    print("Nessuna PR idonea")


if __name__ == "__main__":
    main()
