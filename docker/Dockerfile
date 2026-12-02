FROM node:22-bookworm-slim AS ksefpdf
WORKDIR /tools/ksef-official-pdf
COPY tools/ksef-official-pdf/package.json tools/ksef-official-pdf/package-lock.json ./
RUN npm ci --omit=dev
COPY tools/ksef-official-pdf/render.mjs ./render.mjs
COPY tools/ksef-official-pdf/vendor ./vendor

FROM python:3.13-slim

ARG IFG_GIT_COMMIT=unknown
LABEL ifg.git.commit="${IFG_GIT_COMMIT}" \
      org.opencontainers.image.revision="${IFG_GIT_COMMIT}"

ENV TZ=UTC \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Zależności systemowe wymagane przez WeasyPrint (libpango, libcairo) + curl (healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libpangocairo-1.0-0 \
    libgdk-pixbuf-2.0-0 \
    libcairo2 \
    libfontconfig1 \
    fonts-liberation \
    shared-mime-info \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY app ./app

COPY alembic.ini ./
COPY alembic ./alembic
COPY --from=ksefpdf /usr/local/bin/node /usr/local/bin/node
COPY --from=ksefpdf /tools/ksef-official-pdf /app/tools/ksef-official-pdf
ENV IFG_KSEF_PDF_TOOL_DIR=/app/tools/ksef-official-pdf

RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir --no-build-isolation .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
