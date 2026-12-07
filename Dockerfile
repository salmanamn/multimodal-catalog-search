# The search API and the ingest job: one image, two commands (D32, D35).
#
#   api     the laptop's image: the embed group (torch for the CPU, open_clip) and the profile's model, baked in as
#           its own layer from a named build context. scripts/build_image.py builds it:
#             docker build --target api --build-context model=data/models/<repo>/<revision> \
#               --build-arg MODEL_PATH=data/models/<repo>/<revision> --tag catalog-api:local .
#   api-ci  CI's image: no torch, no model, ENCODER=fake (D12, D15); the same base, layout, user and command.
#
# Layout: /app mirrors the repo (src/, scripts/, models/*.manifest, dataset/, versions.env), the project installed
# editable into /app/.venv, so the code finds models/ and data/ exactly as on the laptop. The runtime stages have no
# pip, no uv and no compiler; they run as uid 10001 on a read-only root filesystem (compose, D33).

ARG PYTHON_REF=python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

# --- Build stages: uv resolves the lock into /app/.venv (deps first, for the layer cache, then the project) ----------
FROM ${PYTHON_REF} AS builder-base
ENV UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.13 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1
RUN pip install --no-cache-dir --disable-pip-version-check uv==0.13.8
WORKDIR /app
COPY pyproject.toml uv.lock ./

FROM builder-base AS builder-ci
RUN uv sync --locked --no-default-groups --no-install-project
COPY src/ src/
RUN uv sync --locked --no-default-groups

FROM builder-base AS builder
# torch and torchvision come from the PyTorch CPU index named in pyproject.toml (D12)
RUN uv sync --locked --no-default-groups --group embed --no-install-project
COPY src/ src/
RUN uv sync --locked --no-default-groups --group embed

# --- Runtime base: no package installer, a numeric non-root user, caches in /tmp (a tmpfs at run time) --------------
FROM ${PYTHON_REF} AS base
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/cache \
    HF_HOME=/tmp/hf \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TORCH_HOME=/tmp/torch
# Debian security updates published after the base image was built (D34)
RUN apt-get update && apt-get upgrade --yes --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN python -m pip uninstall --yes --quiet pip \
    && rm -rf /usr/local/lib/python3.13/ensurepip \
    && groupadd --gid 10001 catalog \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin catalog \
    && mkdir -p /app/data/embeddings \
    && chown 10001:10001 /app/data/embeddings
WORKDIR /app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=10s --start-period=300s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["uvicorn", "--factory", "catalog.api.app:create_app_from_env", "--host", "0.0.0.0", "--port", "8000", \
     "--no-server-header", "--timeout-graceful-shutdown", "10"]
USER 10001:10001

# --- CI: the fake encoder (D15) ------------------------------------------------------------------------------------
FROM base AS api-ci
COPY --from=builder-ci /app/.venv /app/.venv
COPY versions.env ./
COPY models/ models/
COPY dataset/ dataset/
COPY scripts/ scripts/
COPY src/ src/
ENV ENCODER=fake

# --- The laptop's image: the profile's model, checked against its manifest while building ------------------------
FROM base AS api
ARG MODEL_PATH
COPY --from=builder /app/.venv /app/.venv
# The model before the code: a code change doesn't copy 1.5 GB again. Root-owned, read-only for uid 10001.
COPY --from=model . /app/${MODEL_PATH}/
COPY versions.env ./
COPY models/ models/
COPY dataset/ dataset/
COPY scripts/ scripts/
COPY src/ src/
# Every file's size and hash against models/<INDEX_MODEL>.manifest, offline (the API checks again at start)
RUN ["python", "scripts/fetch_model.py", "--offline"]
ARG GIT_REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/salmanamn/multimodal-catalog-search" \
      org.opencontainers.image.revision="${GIT_REVISION}" \
      org.opencontainers.image.licenses="MIT"
