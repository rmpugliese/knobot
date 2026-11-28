"""Token, vincolo alle origini e quota."""
from __future__ import annotations

from tests.conftest import ORIGINE, TOKEN, TOKEN_SPENTO

BODY = {"messages": [{"role": "user", "content": "ciao"}]}


def codice(response) -> str:
    return response.json()["detail"]["code"]


def test_token_assente(client):
    r = client.post("/chat", json=BODY)
    assert r.status_code == 401
    assert codice(r) == "token_missing"


def test_token_sconosciuto(client):
    r = client.post("/chat", json=BODY, headers={"X-Installation-Token": "inventato"})
    assert r.status_code == 401
    assert codice(r) == "token_unknown"


def test_installazione_revocata(client):
    r = client.post("/chat", json=BODY, headers={"X-Installation-Token": TOKEN_SPENTO})
    assert r.status_code == 401
    assert codice(r) == "token_disabled"


def test_origine_estranea(client):
    r = client.post(
        "/chat",
        json=BODY,
        headers={"X-Installation-Token": TOKEN, "Origin": "https://sito-altrui.it"},
    )
    assert r.status_code == 403
    assert codice(r) == "origin_not_allowed"


def test_origine_dichiarata(client):
    r = client.post("/chat", json=BODY, headers={"X-Installation-Token": TOKEN, "Origin": ORIGINE})
    assert r.status_code == 200


def test_origine_assente_non_viene_rifiutata(client):
    """Le richieste che non partono da una pagina non mandano l'Origin.
    Rifiutarle renderebbe l'API inutilizzabile fuori dal browser senza
    guadagnare sicurezza: chi attacca con uno script se la scrive da se'."""
    assert client.post("/chat", json=BODY, headers={"X-Installation-Token": TOKEN}).status_code == 200


def test_quota_superata(client):
    headers = {"X-Installation-Token": TOKEN}
    for _ in range(3):  # rate_limit_per_minute = 3 nella configurazione di prova
        assert client.post("/chat", json=BODY, headers=headers).status_code == 200

    r = client.post("/chat", json=BODY, headers=headers)
    assert r.status_code == 429
    assert codice(r) == "rate_limited"
    assert int(r.headers["Retry-After"]) > 0


def test_la_quota_e_per_installazione(client):
    """Esaurire la quota di un'installazione non deve bloccarne un'altra."""
    headers = {"X-Installation-Token": TOKEN}
    for _ in range(4):
        client.post("/chat", json=BODY, headers=headers)

    r = client.post("/chat", json=BODY, headers={"X-Installation-Token": TOKEN_SPENTO})
    assert r.status_code == 401  # revocata, non 429: il conteggio e' separato


def test_health_non_espone_alcun_token(client):
    r = client.get("/health")
    assert r.status_code == 200
    corpo = r.text
    assert TOKEN not in corpo
    assert TOKEN_SPENTO not in corpo


def test_health_dice_se_il_pack_ha_i_guardrail(client):
    """Un prompt senza limiti clinici che finisce in produzione per
    distrazione, in questo dominio, e' un incidente: si deve vedere da fuori.
    E non si deduce da una costante — si legge dal pack caricato."""
    corpo = client.get("/health").json()
    assert corpo["prompt"] == "completo"
    dichiarati = [r.nome for r in client.app.state.wiki_config.guardrail]
    assert dichiarati
    assert corpo["guardrail"] == dichiarati


def test_un_pack_senza_guardrail_lo_dichiara(client, monkeypatch):
    import dataclasses

    wiki = client.app.state.wiki_config
    client.app.state.wiki_config = dataclasses.replace(wiki, guardrail=())
    try:
        corpo = client.get("/health").json()
        assert corpo["prompt"] == "senza guardrail"
        assert corpo["guardrail"] == []
    finally:
        client.app.state.wiki_config = wiki


def test_reload_richiede_un_token(client):
    """Ricaricare non e' distruttivo, ma non e' un'operazione pubblica."""
    assert client.post("/reload").status_code == 401


def test_health_dice_quanto_ha_caricato(client):
    corpo = client.get("/health").json()
    assert "pagine" in corpo
    assert "contesto_caricato" in corpo


# ---------- il feedback ----------

TURNO = "0123456789abcdef0123456789abcdef"


def test_il_feedback_accetta_su_e_giu(client):
    for valore in ("su", "giu"):
        r = client.post(
            "/feedback", json={"turno": TURNO, "valore": valore},
            headers={"X-Installation-Token": TOKEN},
        )
        assert r.status_code == 204


def test_il_feedback_rifiuta_il_resto(client):
    for corpo in (
        {"turno": TURNO, "valore": "forse"},
        {"turno": "non-un-id", "valore": "su"},
        {"turno": TURNO},
    ):
        r = client.post("/feedback", json=corpo, headers={"X-Installation-Token": TOKEN})
        assert r.status_code == 422


def test_il_feedback_vuole_il_token_e_l_origine_giusta(client):
    corpo = {"turno": TURNO, "valore": "su"}
    assert client.post("/feedback", json=corpo).status_code == 401
    r = client.post(
        "/feedback", json=corpo,
        headers={"X-Installation-Token": TOKEN, "Origin": "https://sito-altrui.it"},
    )
    assert r.status_code == 403
