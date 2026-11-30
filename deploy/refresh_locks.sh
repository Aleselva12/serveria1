#!/bin/sh
# Regenerates every hashed Python lock the images and CI install from.
# Extra arguments go to uv for the Linux image locks, for example:
#   deploy/refresh_locks.sh                            same versions (after editing inputs)
#   deploy/refresh_locks.sh --upgrade-package filelock  one fix only
#   deploy/refresh_locks.sh --upgrade                   everything (weekly workflow)
# requirements-dev.lock starts from the deploy lock, so CI tests the production versions.
set -eu
cd "$(dirname "$0")/.."
LINUX="--python-version 3.12 --python-platform x86_64-unknown-linux-gnu --generate-hashes --no-annotate --no-header --quiet"
uv pip compile requirements-core.txt $LINUX "$@" -o requirements-deploy.lock
uv pip compile requirements-audio-cpu.txt -c requirements-deploy.lock $LINUX "$@" -o requirements-deploy-audio.lock
uv pip compile requirements-build.txt $LINUX "$@" -o requirements-build.lock
uv pip compile terminal_service/requirements.in $LINUX "$@" -o terminal_service/requirements.lock
cp requirements-deploy.lock requirements-dev.lock
uv pip compile requirements-test.txt --universal --python-version 3.12 --generate-hashes \
  --no-annotate --no-header --quiet -o requirements-dev.lock
