# knobot: una sola immagine per tutti i pack.
#
# Dentro ci sono il motore e il widget compilato, e i profili dei modelli come
# punto di partenza. Niente pack, niente segreti, niente log: stanno nella
# cartella dati, montata in /dati, che il motore riempie alla prima
# configurazione dal browser. Vedi docs/installazione.md.

# ---------- il widget ----------
FROM node:24-alpine AS widget
WORKDIR /widget
COPY widget/package.json widget/package-lock.json ./
RUN npm ci
COPY widget/ ./
RUN npm run build

# ---------- il motore ----------
FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.16 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1

WORKDIR /app
# Prima le dipendenze, poi il codice: cambiando il codice, lo strato delle
# dipendenze resta in cache.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ backend/
COPY modelli.json installations.example.json ./
COPY scripts/ scripts/
COPY --from=widget /widget/dist/knobot.js widget/dist/knobot.js

# Non root. L'uid 1000 e' quello che la cartella dati sul server deve avere
# (la guida dice come).
RUN useradd --system --uid 1000 --create-home knobot \
    && mkdir /dati && chown knobot /dati

ENV PATH=/app/.venv/bin:$PATH \
    KNOBOT_DATI=/dati
USER knobot
EXPOSE 8000

# Dietro Nginx Proxy Manager: le intestazioni del proxy dicono se la
# richiesta e' arrivata in https, e il cookie del cruscotto esce Secure. Si
# accettano da chiunque perche' il servizio non apre porte: lo raggiunge solo
# chi sta sulla rete Docker del proxy.
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-access-log"]
