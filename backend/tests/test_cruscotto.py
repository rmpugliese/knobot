"""Il cruscotto: chi entra, e chi no."""
from __future__ import annotations

import pytest

from app.admin.sicurezza import (
    COOKIE, Tentativi, crea_sessione, hash_password, leggi_sessione, verifica_password,
)
from app.config import settings

PASSWORD = "una-password-lunga-di-prova"
SEGRETO = "segreto-di-prova"


@pytest.fixture
def cruscotto(make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _entra(client, password=PASSWORD, utente="roberto"):
    return client.post(
        "/admin/accesso",
        content=f"utente={utente}&password={password}",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


# ---------- password e sessione ----------

def test_la_password_si_verifica_contro_l_hash():
    salvato = hash_password(PASSWORD)
    assert PASSWORD not in salvato
    assert verifica_password(PASSWORD, salvato)
    assert not verifica_password("un'altra", salvato)
    assert not verifica_password(PASSWORD, "non-un-hash")


def test_una_sessione_alterata_o_scaduta_non_vale():
    valore = crea_sessione("roberto", SEGRETO, ora=1000)
    assert leggi_sessione(valore, SEGRETO, ora=1001) == "roberto"
    assert leggi_sessione(valore, "un-altro-segreto", ora=1001) is None
    dati, firma = valore.rsplit(".", 1)
    assert leggi_sessione(dati + "." + "0" * len(firma), SEGRETO, ora=1001) is None
    assert leggi_sessione(valore, SEGRETO, ora=1000 + 9 * 3600) is None


def test_il_sesto_tentativo_aspetta():
    t = Tentativi()
    for i in range(5):
        assert t.attesa(ora=100 + i) == 0
        t.sbagliato(ora=100 + i)
    assert t.attesa(ora=106) > 0
    # Passato il minuto si riprova.
    assert t.attesa(ora=200) == 0


# ---------- le pagine ----------

def test_senza_sessione_si_torna_all_accesso(cruscotto):
    r = cruscotto.get("/admin", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/accesso"


def test_con_la_password_giusta_si_entra(cruscotto):
    r = _entra(cruscotto)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    cookie = r.headers["set-cookie"]
    assert COOKIE in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert cruscotto.get("/admin").status_code == 200


def test_con_la_password_sbagliata_no(cruscotto):
    r = _entra(cruscotto, password="sbagliata")
    assert r.status_code == 200 and "sbagliati" in r.text
    assert cruscotto.get("/admin", follow_redirects=False).status_code == 303


def test_uscendo_la_sessione_finisce(cruscotto):
    _entra(cruscotto)
    cruscotto.post("/admin/esci", follow_redirects=False)
    assert cruscotto.get("/admin", follow_redirects=False).status_code == 303


def test_senza_configurazione_dice_come_fare(make_client, monkeypatch):
    for v in ("ADMIN_UTENTE", "ADMIN_PASSWORD_HASH", "ADMIN_SEGRETO"):
        monkeypatch.setenv(v, "")
    settings.cache_clear()
    client = make_client()
    try:
        r = client.get("/admin/accesso")
        assert "non è ancora configurato" in r.text and "backend.app.admin password" in r.text
    finally:
        client.__exit__(None, None, None)
        settings.cache_clear()


# ---------- i prompt ----------

import json  # noqa: E402
import shutil  # noqa: E402
from pathlib import Path  # noqa: E402

from app.admin import prompt  # noqa: E402
from app.pack import TETTO_PROMPT  # noqa: E402
from tests.pacco import PACK  # noqa: E402


@pytest.fixture
def copia(tmp_path) -> Path:
    """Il pack di esempio in una cartella usa e getta: i test lo riscrivono."""
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    return pack


@pytest.fixture
def con_strumento(copia) -> Path:
    (copia / "mcp_servers.json").write_text(json.dumps({"servers": [{
        "name": "registro", "url": "https://esempio.invalid/sse",
        "tools": {"cerca": {"quando": ["prima situazione", "seconda situazione"],
                            "dopo_il_risultato": "Cita ogni voce."}},
    }]}), encoding="utf-8")
    return copia


def _voce(pack, id):
    return next(v for v in prompt.elenco(pack) if v.id == id)


def test_l_elenco_dice_da_dove_viene_ogni_prompt(copia):
    voci = prompt.elenco(copia)
    assert _voce(copia, "sistema").modificabile
    motore = [v for v in voci if v.origine == prompt.MOTORE]
    assert motore and not any(v.modificabile for v in motore)
    assert all(v.dove.startswith(("backend/app/agent/prompts.py", "backend/app/agent/regole.py")) for v in motore)
    assert {v.id for v in voci if v.origine == prompt.PACK} >= {"sistema", "guardrail-0"}


def test_un_prompt_del_pack_cambiato_entra_nel_prompt_composto(copia):
    testo = _voce(copia, "sistema").testo + "\nRiga nuova scritta dal cruscotto."
    prompt.salva(copia, "sistema", testo.replace("\n", "\r\n"))
    composto, _ = prompt.composto(copia)
    assert "Riga nuova scritta dal cruscotto." in composto
    assert "\r" not in (copia / "prompts" / "sistema.md").read_text(encoding="utf-8")


def test_un_prompt_oltre_il_tetto_non_si_salva(copia):
    file = copia / "prompts" / "sistema.md"
    prima = file.read_text(encoding="utf-8")
    with pytest.raises(prompt.NonSalvato) as exc:
        prompt.salva(copia, "sistema", "parola " * (TETTO_PROMPT * 4))
    assert any("tetto" in p for p in exc.value.problemi)
    assert file.read_text(encoding="utf-8") == prima


def test_un_guardrail_vuoto_non_si_salva(copia):
    prima = (copia / "pack.json").read_text(encoding="utf-8")
    with pytest.raises(prompt.NonSalvato):
        prompt.salva(copia, "guardrail-0", "   ")
    assert (copia / "pack.json").read_text(encoding="utf-8") == prima


def test_un_prompt_del_motore_non_si_salva(copia):
    with pytest.raises(KeyError):
        prompt.salva(copia, "motore-sistema", "altro")


def test_le_schede_degli_strumenti_si_cambiano(con_strumento):
    voci = {v.id: v for v in prompt.elenco(con_strumento)}
    assert voci["quando:registro:cerca"].testo == "prima situazione\n\nseconda situazione"
    prompt.salva(con_strumento, "quando:registro:cerca", "una\n\ndue\n\ntre")
    prompt.salva(con_strumento, "dopo:registro:cerca", "Cita il codice.")
    scheda = json.loads((con_strumento / "mcp_servers.json").read_text())["servers"][0]["tools"]["cerca"]
    assert scheda["quando"] == ["una", "due", "tre"]
    assert scheda["dopo_il_risultato"] == "Cita il codice."


def test_ogni_prompt_sta_in_un_passo_del_turno(con_strumento):
    voci = prompt.elenco(con_strumento)
    assert {v.passo for v in voci} <= set(prompt.ID_PASSI)
    passi = prompt.per_passo(voci)
    assert [p.id for p, _, _ in passi] == list(prompt.ID_PASSI)
    assert sum(len(m) + len(c) for _, m, c in passi) == len(voci)
    dove = {p.id: ({v.id for v in m}, {v.id for v in c}) for p, m, c in passi}
    # La verifica e' codice: nessun prompt.
    assert dove["verifica"] == (set(), set())
    assert dove["scelta"] == ({"motore-scelta"}, {"quando:registro:cerca"})
    assert "dopo:registro:cerca" in dove["dati"][1]
    assert {"sistema", "guardrail-0", "guardrail-1"} <= dove["risposta"][1]
    assert "ripiego" in dove["correzione"][1]


def test_i_prompt_del_pack_si_chiamano_per_ruolo(con_strumento):
    """Il titolo dice il ruolo; il nome dato dal pack resta un'etichetta."""
    voci = {v.id: v for v in prompt.elenco(con_strumento)}
    regole = json.loads((con_strumento / "pack.json").read_text())["guardrail"]["regole"]
    for i, r in enumerate(regole):
        v = voci[f"guardrail-{i}"]
        assert v.titolo in ("Regola", "Regola in coda") and v.etichetta == r["nome"]
        assert r["nome"] not in v.titolo
    assert voci["quando:registro:cerca"].titolo == "Quando usare lo strumento"
    assert voci["quando:registro:cerca"].etichetta == "cerca"


def test_il_ripiego_del_pack_si_cambia(copia):
    prompt.salva(copia, "ripiego", "Non so rispondere: scrivici.")
    assert json.loads((copia / "pack.json").read_text())["ripiego"] == "Non so rispondere: scrivici."


@pytest.fixture
def cruscotto_su_copia(copia, monkeypatch, make_client):
    monkeypatch.setenv("PACK_DIR", str(copia))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _salva(client, id, testo):
    from urllib.parse import quote
    return client.post(
        f"/admin/prompt/{id}", content=f"testo={quote(testo)}",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


def test_la_pagina_dei_prompt_vuole_l_accesso(cruscotto):
    r = cruscotto.get("/admin/prompt", follow_redirects=False)
    assert r.status_code == 303


def test_il_prompt_salvato_vale_dal_turno_dopo(cruscotto_su_copia):
    pagina = cruscotto_su_copia.get("/admin/prompt")
    assert pagina.status_code == 200 and "Come si lavora" in pagina.text
    vecchio = _voce(Path(settings().pack_path), "sistema").testo
    r = _salva(cruscotto_su_copia, "sistema", vecchio + "\nDal cruscotto.")
    assert r.status_code == 303 and "salvato=sistema" in r.headers["location"]
    stato = cruscotto_su_copia.app.state
    assert "Dal cruscotto." in stato.wiki_config.sistema
    assert "Dal cruscotto." in stato.agent.wiki.sistema


def test_la_pagina_mostra_il_turno_e_apre_il_passo_giusto(cruscotto_su_copia):
    pagina = cruscotto_su_copia.get("/admin/prompt").text
    for p in prompt.PASSI:
        assert f'id="passo-{p.id}"' in pagina and p.titolo in pagina
    # Aperto il passo del prompt appena salvato: la correzione, per il ripiego.
    assert '"correzione"' in cruscotto_su_copia.get("/admin/prompt?salvato=ripiego").text
    assert '"risposta"' in pagina
    assert "Riparti dal modello" in pagina


def test_il_prompt_rifiutato_resta_nella_casella(cruscotto_su_copia):
    r = _salva(cruscotto_su_copia, "guardrail-0", " ")
    assert r.status_code == 200 and "Non salvato" in r.text
    assert _salva(cruscotto_su_copia, "motore-sistema", "x").status_code == 404


# ---------- la chiusura della fase ----------

@pytest.mark.parametrize("metodo, url", [
    ("get", "/admin"), ("get", "/admin/prompt"), ("post", "/admin/prompt/sistema"),
    ("get", "/admin/prova"), ("post", "/admin/prova"), ("get", "/admin/widget"), ("get", "/admin/widget/sito"),
    ("get", "/admin/installazioni"), ("post", "/admin/installazioni"),
    ("post", "/admin/widget/aspetto"), ("post", "/admin/widget/indirizzo"),
    ("get", "/admin/chatbot"), ("post", "/admin/chatbot/testi"), ("post", "/admin/chatbot/parametri"),
    ("get", "/admin/regole"), ("post", "/admin/regole/comune/pericolo"), ("post", "/admin/regole/regola"),
    ("get", "/admin/sorgenti"), ("post", "/admin/sorgenti"),
    ("get", "/admin/conoscenza/mappa"), ("post", "/admin/conoscenza/mappa"),
    ("post", "/admin/regole/togli"), ("post", "/admin/regole/sposta"), ("post", "/admin/regole/banco"),
    ("post", "/admin/installazioni/cambia"), ("post", "/admin/installazioni/accesa"),
    ("get", "/admin/conversazioni"), ("get", "/admin/conversazioni/abc"),
    ("get", "/admin/modello"), ("post", "/admin/modello/attiva"),
    ("post", "/admin/modello/ragionamento"), ("post", "/admin/modello/nuovo"),
    ("post", "/admin/modello/prova"),
    ("get", "/admin/strumenti"), ("post", "/admin/strumenti/server"),
    ("post", "/admin/strumenti/server/x/acceso"), ("post", "/admin/strumenti/scheda/x/y"),
    ("post", "/admin/strumenti/prova"), ("post", "/admin/strumenti/email"),
    ("post", "/admin/strumenti/posta"), ("post", "/admin/strumenti/email/x/prova"),
])
def test_nessuna_pagina_del_cruscotto_risponde_senza_sessione(cruscotto, metodo, url):
    r = getattr(cruscotto, metodo)(url, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/accesso"


def test_le_pagine_del_cruscotto_non_nominano_un_dominio():
    """Lo stesso controllo del motore (Fase 12), sui modelli delle pagine."""
    import re
    from pathlib import Path

    from app.admin import pagine
    from app.pack import vocabolario
    from tests.pacco import PACK

    parole = vocabolario(PACK)
    assert parole
    trovate = []
    for file in sorted(Path(pagine.QUI).rglob("*")):
        if file.suffix not in (".html", ".css", ".js"):
            continue
        testo = file.read_text(encoding="utf-8")
        trovate += [
            f"{file.name}: {p}" for p in parole
            if re.search(rf"\b{re.escape(p)}", testo, re.IGNORECASE)
        ]
    assert trovate == []


def test_la_pagina_iniziale_conta_i_pollici_su_e_giu(cruscotto):
    from datetime import datetime, timezone
    oggi = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    righe = [
        {"tipo": "feedback", "quando": oggi, "turno": "a", "valore": "su"},
        {"tipo": "feedback", "quando": oggi, "turno": "b", "valore": "giu"},
        {"tipo": "feedback", "quando": oggi, "turno": "b", "valore": "su"},  # ha cambiato idea
        {"tipo": "feedback", "quando": oggi, "turno": "c", "valore": "giu"},
    ]

    class Finto:
        def righe(self, giorni=None):
            return righe

    cruscotto.app.state.registro = Finto()
    _entra(cruscotto)
    pagina = cruscotto.get("/admin").text
    assert "<span>2</span>pollici su" in pagina and "<span>1</span>pollici giù" in pagina
    assert "pollice=giu" in pagina
