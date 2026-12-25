"""Keep full pip-audit results visible. Only tolerate the verified API mitigation."""

import json
import subprocess
import sys

ADVISORY = "GHSA-rr9w-vmjp-9cg9"


def allowed(lock, report, code):
    packages = report["dependencies"]
    if not packages or any("skip_reason" in package for package in packages):
        return False
    findings = [(p, v) for p in packages for v in p["vulns"]]
    if not findings:
        return code == 0
    if code != 1 or len(findings) != 1 or lock not in {"requirements-deploy.lock", "requirements-dev.lock"}:
        return False
    package, issue = findings[0]
    return (
        package["name"].lower() == "pillow"
        and package["version"] == "13.0.0"
        and issue["id"] == ADVISORY
        and issue["fix_versions"] == []
    )


def main():
    failed = False
    for lock in sys.argv[1:]:
        print(f"::group::{lock}", flush=True)
        result = subprocess.run(
            ["pip-audit", "--disable-pip", "--require-hashes", "-r", lock, "--format", "json"],
            capture_output=True,
            text=True,
            timeout=240,
        )
        print(result.stderr)
        report = json.loads(result.stdout)
        for package in report["dependencies"]:
            for issue in package["vulns"]:
                print(package["name"], package["version"], issue["id"], issue["fix_versions"])
        if not allowed(lock, report, result.returncode):
            failed = True
        elif result.returncode:
            print(f"::warning::{ADVISORY} in {lock}. Requires the Docker ImageMath exclusion check.")
        print("::endgroup::")
    return int(failed or not sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
