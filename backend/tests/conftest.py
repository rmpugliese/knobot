"""Impalcatura dei test.

Nessun test richiede LM Studio acceso: il modello e' sostituito da un finto
endpoint o da un agente di prova. Un test che dipende da un servizio esterno
fallisce per ragioni che non hanno a che fare con il codice.
"""
from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.pacco import PACK

# Prima di ogni import dell'app: l'ambiente vince sul `.env`, cosi' i test
# girano sul pack di esempio qualunque pack serva il processo di sviluppo.
os.environ["PACK_DIR"] = str(PACK)
# Il registro delle conversazioni scrive in una cartella usa e getta: un
# test non deve lasciare righe in logs/ del progetto.
import tempfile  # noqa: E402

os.environ["LOG_DIR"] = tempfile.mkdtemp(prefix="knobot-registro-")

from app.api.security import RateLimiter  # noqa: E402
from app.installations import InstallationRegistry  # noqa: E402
from app.main import create_app  # noqa: E402

TOKEN = "tok_prova"
TOKEN_SPENTO = "tok_revocato"
ORIGINE = "https://esempio.it"


@pytest.fixture
def installations_file(tmp_path: Path) -> Path:
    path = tmp_path / "installations.json"
    path.write_text(
        json.dumps(
            {
                "installations": [
                    {
                        "token": TOKEN,
                        "name": "Prova",
                        "origins": [ORIGINE, "*.staging.esempio.it"],
                        "rate_limit_per_minute": 3,
                        "enabled": True,
                    },
                    {
                        "token": TOKEN_SPENTO,
                        "name": "Revocata",
                        "origins": [ORIGINE],
                        "rate_limit_per_minute": 10,
                        "enabled": False,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


class StubAgent:
    """Agente che riproduce una sequenza di eventi decisa dal test."""

    def __init__(self, events: list[dict[str, Any]] | None = None, raises: bool = False) -> None:
        self.events = events or [{"type": "token", "text": "ciao"}, {"type": "done"}]
        self.raises = raises
        self.seen: list[dict[str, Any]] | None = None

    async def run(
        self,
        messages: list[dict[str, Any]],
        traccia=None,
        strumenti_ammessi: list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        self.seen = messages
        self.ammessi = strumenti_ammessi
        for event in self.events:
            yield event
        if self.raises:
            raise RuntimeError("guasto simulato")


@pytest.fixture
def make_client(installations_file: Path):
    """Restituisce una fabbrica: dato un agente, un client HTTP sull'app."""

    def factory(agent: Any | None = None) -> TestClient:
        app = create_app()
        client = TestClient(app)
        client.__enter__()  # esegue il lifespan

        registry = InstallationRegistry(installations_file)
        registry.load()
        app.state.installations = registry
        app.state.rate_limiter = RateLimiter()
        app.state.agent = agent or StubAgent()
        return client

    return factory


@pytest.fixture
def client(make_client):
    c = make_client()
    yield c
    c.__exit__(None, None, None)


def parse_sse(body: str) -> list[dict[str, Any]]:
    return [
        json.loads(line[5:].strip())
        for line in body.splitlines()
        if line.startswith("data:") and line[5:].strip()
    ]


def auth(origin: str | None = None) -> dict[str, str]:
    headers = {"X-Installation-Token": TOKEN}
    if origin:
        headers["Origin"] = origin
    return headers
