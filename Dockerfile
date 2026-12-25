FROM python:3.13-slim-bookworm AS python-runtime
# Apply Debian fixes even when the upstream Python image has not been rebuilt yet.
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade \
        libpam0g libpam-modules libpam-modules-bin libpam-runtime libzstd1 zlib1g login passwd \
        bsdutils libblkid1 libc-bin libc6 libmount1 libsmartcols1 libuuid1 mount util-linux util-linux-extra \
    && rm -rf /var/lib/apt/lists/*
# Same idea for pip: the base image can ship a version with known advisories.
# pip only installs the locked dependencies at build time; no Cora process uses
# it, so every final image uninstalls it (with the setuptools parts it vendors).
COPY requirements-build.lock /tmp/requirements-build.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-build.lock && rm /tmp/requirements-build.lock

FROM python-runtime AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements-deploy.lock ./
# GHSA-rr9w-vmjp-9cg9. Exclude unused ImageMath in the installation layer.
RUN pip install --no-cache-dir --require-hashes -r requirements-deploy.lock \
    && python -c "from pathlib import Path; from PIL import _imagingmath; Path(_imagingmath.__file__).unlink()" \
    && python -c "import importlib.util as u; from PIL import Image; assert u.find_spec('PIL._imagingmath') is None; assert Image.new('RGB',(2,2)).resize((1,1)).size == (1,1)" \
    && pip uninstall --yes pip
COPY . .
ARG CORA_GIT_COMMIT=
RUN printf '%s' "$CORA_GIT_COMMIT" > /app/.cora-revision
ARG CORA_UID=1000
ARG CORA_GID=1000
# Host updater extracts sources under umask 0077. COPY retains those modes:
# root-owned directories must be traversable by the non-root API/test process.
RUN chmod -R a+rX /app && groupadd --gid ${CORA_GID} cora && useradd --uid ${CORA_UID} --gid cora --create-home cora
USER cora
CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers", "--timeout-graceful-shutdown", "310"]

FROM api AS api-audio-cpu
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-deploy-audio.lock ./
# The api stage removed pip: bring it back from the offline bundled wheel, move it
# to the locked version, install the audio dependencies and remove it again.
RUN python -m ensurepip --default-pip \
    && python -m pip install --no-cache-dir --require-hashes -r /app/requirements-build.lock \
    && python -m pip install --no-cache-dir --require-hashes -r requirements-deploy-audio.lock \
    && python -m pip uninstall --yes pip
USER cora

# Optional personal terminal: no application data, Docker socket, or host shell.
FROM python-runtime AS terminal
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY terminal_service/requirements.lock ./requirements.lock
RUN pip install --no-cache-dir --require-hashes -r requirements.lock && pip uninstall --yes pip \
    && useradd --uid 10001 --create-home terminal
COPY terminal_service/ ./terminal_service/
RUN chmod -R a+rX /app
USER terminal
# Credential-free SSH handshake (host key + password offered), cached 60 s by the service.
HEALTHCHECK --interval=5m --timeout=20s --start-period=60s --start-interval=10s --retries=2 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8022/terminal/health', timeout=18)"]
CMD ["python", "-m", "uvicorn", "terminal_service.app:app", "--host", "0.0.0.0", "--port", "8022", "--workers", "1", "--no-proxy-headers", "--no-access-log", "--ws-max-size", "16384", "--ws-max-queue", "8"]

FROM node:26-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_API_BASE_URL=/backend
RUN npm run build

FROM nginx:1.31.11-alpine AS web
# Keep the maintained stable Nginx line and apply Alpine security updates.
# OS upgrades alone cannot patch Nginx pinned by the retired 1.28 image.
RUN apk upgrade --no-cache
COPY deploy/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=frontend /build/dist /usr/share/nginx/html
