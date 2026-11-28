"""Il lint guarda l'insieme, non la singola pagina.

I numeri in questi test vengono dalla wiki vera: sono il banco di prova della
Fase 5. Ogni difetto qui sotto e' stato trovato a mano indagando, e il lint
deve arrivarci da solo — altrimenti non serve a niente.
"""
from __future__ import annotations


import pytest

from app.sources.config import SourcesConfig
from app.wiki.config import WikiConfig
from app.wiki.lint import GRAVE, Lint, rapporto
from tests.pacco import PACK



@pytest.fixture(scope="module")
def lint() -> Lint:
    return Lint(
        WikiConfig.load(PACK / "pack.json"),
        SourcesConfig.load(PACK / "sources.json"),
    )


def test_le_testimonianze_non_sono_orfane(lint):
    """Sono orfane per progetto — una pagina di terapia non cita mai una
    storia — e segnalarle riempirebbe il rapporto di quaranta falsi allarmi."""
    tipi = {dict(r.prove)["tipo"] for r in lint.pagine_orfane()}
    assert not (tipi & set(lint.wiki.tipi_con("esperienza")))


def test_trova_le_sorgenti_che_non_sono_diventate_contenuto(lint):
    """Il difetto che la Fase 3 si e' portata dietro senza accorgersene: la
    pagina prodotta veniva rifiutata, il contenuto spariva, e dal lato delle
    pagine era tutto a posto."""
    persi = {r.soggetto for r in lint.sorgenti_perse()}
    assert persi
    usate = set()
    for page in lint.pagine:
        usate |= set(page.fonti)
    assert not (persi & usate)


def test_un_concetto_qualificato_conta_come_coperto(lint):
    """`smielatura` e' coperta da `smielatura-manuale`: stesso concetto, un
    aggettivo in piu'. Nel pack gbm, `resezione` da `resezione-chirurgica`."""
    mancanti = {r.soggetto for r in lint.concetti_mancanti()}
    assert "smielatura" not in mancanti
    assert "varroa" not in mancanti


def test_una_tecnica_particolare_non_copre_il_concetto(lint):
    """«Radioterapia con anticorpi monoclonali» inizia con la parola giusta ma
    e' un'altra cosa: un aggettivo qualifica lo stesso concetto, tre parole ne
    fanno un altro.

    Su dati costruiti e non sulla wiki viva: quando la pagina «radioterapia» e'
    stata scritta, un test che asseriva la sua assenza e' diventato rosso senza
    che la regola fosse cambiata. Un test deve fissare un comportamento, non
    fotografare uno stato.
    """
    from dataclasses import replace

    from app.wiki.page import Page

    def pagine_finte(nome: str, slug: str):
        return [Page(slug=slug, nome=nome, tipo="concetto")]

    atteso = replace(lint.wiki, voci_attese=("radioterapia",))
    prova = Lint(atteso, lint.sources)

    prova._pagine = pagine_finte("Radioterapia con anticorpi monoclonali", "rt-mab")
    assert {r.soggetto for r in prova.concetti_mancanti()} == {"radioterapia"}

    prova._pagine = pagine_finte("Radioterapia stereotassica", "rt-stereo")
    assert prova.concetti_mancanti() == []

    prova._pagine = pagine_finte("Radioterapia", "radioterapia")
    assert prova.concetti_mancanti() == []


def test_i_concetti_mancanti_sono_gravi(lint):
    assert all(r.livello == GRAVE for r in lint.concetti_mancanti())


def test_ogni_rilievo_si_verifica_senza_rileggere_la_wiki(lint):
    for r in lint.run():
        assert r.soggetto and r.messaggio
        assert r.identita.startswith(r.categoria)


def test_solo_esegue_un_controllo_alla_volta(lint):
    uno = lint.run({"sorgenti_perse"})
    assert {r.categoria for r in uno} == {"sorgente-persa"}


def test_il_rapporto_e_riproducibile(lint):
    """A parita' di wiki il rapporto dev'essere identico, altrimenti `git
    diff` fra due esecuzioni e' illeggibile e non si vede cosa e' cambiato."""
    rilievi = lint.run()
    assert rapporto(rilievi, "2026-01-01", lint.wiki) == rapporto(
        list(reversed(rilievi)), "2026-01-01", lint.wiki
    )


def test_una_wiki_senza_rilievi_non_esplode(lint):
    testo = rapporto([], "2026-01-01", lint.wiki)
    assert "Nessun rilievo" in testo


# ---------- coppie sospette e giudizio ----------

def test_le_coppie_sospette_sono_poche_decine(lint):
    """Il filtro deterministico deve restringere: se ne proponesse centinaia
    sarebbe sbagliato lui, e andrebbe stretto prima di spendere chiamate."""
    coppie = lint.coppie_sospette()
    assert 0 < len(coppie) <= 60


def test_una_pagina_ferma_e_fra_le_coppie(lint):
    """La pagina sulla varroa cita solo l'articolo del 2019, che consigliava
    il trattamento invernale; quello del 2024 dice che non basta piu'. Nel
    pack gbm il caso era MDNA55, la sopravvivenza mediana rivista da 11,64 a
    10,2 mesi fra due bimestri."""
    coppie = {(p.slug, s) for p, s, _ in lint.coppie_sospette()}
    assert ("varroa", "blocco-di-covata-contro-la-varroa") in coppie


def test_una_pagina_non_e_sospetta_verso_una_fonte_che_gia_cita(lint):
    for page, slug, _ in lint.coppie_sospette():
        assert slug not in page.fonti


def test_le_esperienze_restano_fuori_dalle_coppie(lint):
    """Un racconto non afferma fatti, quindi non puo' esserne superato: ciò
    che una persona ha vissuto non invecchia."""
    esperienze = set(lint.wiki.tipi_con("esperienza"))
    assert esperienze
    for page, _, _ in lint.coppie_sospette():
        assert page.tipo not in esperienze


def test_un_no_del_modello_non_produce_rilievi(lint):
    page = lint.pagine[0]
    slug = next(iter(lint.sorgenti))
    assert lint.giudica(page, slug, lambda s, u: "SUPERATA: no") is None


def test_una_frase_inventata_scarta_il_rilievo(lint):
    """Un rilievo che cita una frase che non esiste manda una persona a
    cercare qualcosa che non c'e': è peggio di nessun rilievo."""
    page = next(p for p in lint.pagine if p.slug == "varroa")
    slug = next(iter(lint.sorgenti))
    risposta = (
        "SUPERATA: si\n"
        "PRIMA: una frase che nella pagina non compare in alcun modo davvero\n"
        "DOPO: un'altra frase completamente inventata dal modello stesso\n"
        "PERCHE: perche' si\n"
    )
    assert lint.giudica(page, slug, lambda s, u: risposta) is None


def test_una_risposta_malformata_non_esplode(lint):
    page = lint.pagine[0]
    slug = next(iter(lint.sorgenti))
    assert lint.giudica(page, slug, lambda s, u: "boh, forse") is None


def test_un_rilievo_accettato_esce_dal_conto_ma_resta_scritto(lint):
    """Nascondere un rilievo nel codice significherebbe farlo sparire senza
    che si sappia perche'. Resta in fondo, con il motivo."""
    from app.wiki.lint import DA_VEDERE, Rilievo

    from dataclasses import replace

    rilievo = Rilievo(DA_VEDERE, "prova", "una-pagina", "un messaggio")
    wiki = replace(
        lint.wiki,
        rilievi_accettati={rilievo.identita: "guardato, va bene così"},
    )
    testo = rapporto([rilievo], "2026-01-01", wiki)
    assert "Già guardati" in testo
    assert "una-pagina" in testo
    assert "guardato, va bene così" in testo
    assert "Nessun rilievo aperto" in testo


def test_la_recenza_si_misura_sulla_data_di_aggiornamento(lint):
    """La pagina «Contributi» e' del 2019 ma e' stata corretta nel 2025, dopo
    un cambio di IBAN; l'articolo del 2021 non era mai stato toccato. Misurando
    la data di pubblicazione il documento piu' aggiornato risultava il piu'
    vecchio, e il lint segnalava come superata la versione giusta.

    Il test confrontava quei due documenti veri, e a novembre 2026 si e'
    rotto senza che il codice cambiasse: il sito ha corretto anche l'articolo
    del 2021, e ora e' lui il piu' recente. Un test che fissa un fatto dei
    dati si rompe quando il fatto cambia — qui si fissa la regola: la data e'
    quella di modifica, quando c'e', per ogni sorgente."""
    for slug, dati in lint.sorgenti.items():
        attesa = str(dati.get("modificato") or dati.get("pubblicato") or "")[:10]
        assert lint._anno_fonte(slug) == attesa, slug
    corrette = [
        slug for slug, dati in lint.sorgenti.items()
        if str(dati.get("modificato", ""))[:10] > str(dati.get("pubblicato", ""))[:10]
    ]
    # La regola ha qualcosa da decidere solo se esistono sorgenti corrette
    # dopo la pubblicazione: se sparissero tutte, il test non proverebbe niente.
    assert corrette


def test_un_controllo_non_eseguito_si_dichiara(lint):
    """Senza dirlo, un rapporto che non ha verificato i superamenti sembra
    dire che non ce ne sono — e il `git diff` con l'esecuzione precedente li
    darebbe per risolti."""
    testo = rapporto([], "2026-01-01", lint.wiki, saltati=("i superamenti",))
    assert "non eseguiti" in testo
    assert "i superamenti" in testo


# ---------- le domande rimaste senza risposta (Fase 9) ----------

def _turno(domanda, esito="risposta", pagine=(), strumenti=(), quando="2026-11-22T10:00:00Z", citazioni=1):
    return {"tipo": "turno", "quando": quando, "domanda": domanda, "esito": esito,
            "pagine": list(pagine), "strumenti": list(strumenti), "citazioni": citazioni}


def test_le_domande_senza_risposta_si_contano(lint):
    conversazioni = [
        _turno("come si cura la varroa d'inverno?", esito="ripiego", pagine=["varroa"]),
        _turno("d'inverno come si cura la varroa?", quando="2026-11-23T10:00:00Z"),
        _turno("quanto costa un'arnia?", pagine=["arnia"]),           # ha risposto
        _turno("che ore sono?", strumenti=["x__ora"]),                 # ha risposto uno strumento
        _turno("una domanda caduta", esito="errore"),                  # errore, non lacuna
        {"tipo": "feedback", "turno": "x", "valore": "giu"},
    ]
    prova = Lint(lint.wiki, lint.sources, conversazioni)
    (rilievo,) = prova.domande_senza_risposta()
    assert rilievo.categoria == "domanda-senza-risposta"
    assert "2 volte" in rilievo.messaggio
    # La domanda mostrata e' la piu' recente del gruppo.
    assert "d'inverno come si cura" in rilievo.messaggio
    assert dict(rilievo.prove)["perche'"] == "1 nel ripiego, 1 senza pagine"


def test_una_risposta_senza_citazioni_non_e_una_lacuna(lint):
    """Roberto: una risposta senza citazioni e' comunque una risposta."""
    conversazioni = [_turno("come si allevano le api da miele?", pagine=["a", "b"], citazioni=0)]
    assert Lint(lint.wiki, lint.sources, conversazioni).domande_senza_risposta() == []


def test_senza_registro_la_categoria_non_compare(lint):
    assert lint.domande_senza_risposta() == []


# ---------- le risposte valutate male (Fase 10c) ----------

def _giudizio(turno, chi, punti, manca=False, nota=""):
    return {"turno": turno, "chi": chi, "manca": manca, "nota": nota,
            "punti": dict(zip(("risposta", "citazioni", "regole"), punti))}


def _con_id(turno, domanda, **altro):
    return {**_turno(domanda, **altro), "turno": turno, "sessione": f"s-{turno}"}


CONVERSAZIONI = [
    _con_id("t1", "come si cura la varroa d'inverno?", pagine=["varroa"]),
    _con_id("t2", "d'inverno come si cura la varroa?", pagine=["varroa"], quando="2026-11-23T10:00:00Z"),
    _con_id("t3", "quanto costa un'arnia?", pagine=["arnia"]),
    _con_id("t4", "che ore sono?", esito="ripiego", pagine=["x"]),
]


def test_entrano_nel_lint_solo_i_giudizi_male_di_una_persona(lint):
    valutazioni = [
        _giudizio("t1", "persona", ("male", "bene", "bene"), manca=True, nota="consiglio sbagliato"),
        _giudizio("t2", "persona", ("bene", "male", "da rivedere")),
        _giudizio("t3", "modello", ("male", "male", "male")),           # solo una proposta
    ]
    (r,) = Lint(lint.wiki, lint.sources, CONVERSAZIONI, valutazioni).conversazioni_valutate_male()
    assert r.categoria == "valutata-male" and "2 volte" in r.messaggio
    assert "d'inverno come si cura" in r.messaggio
    prove = dict(r.prove)
    assert prove["male"] == "citazioni" and prove["ultima"] == "2026-11-23"
    assert "valutata-male" in {x.categoria for x in Lint(lint.wiki, lint.sources, CONVERSAZIONI, valutazioni).run()}
    assert Lint(lint.wiki, lint.sources, CONVERSAZIONI).conversazioni_valutate_male() == []


def test_i_contenuti_mancanti_uniscono_le_due_strade():
    from app.wiki.lint import contenuti_mancanti

    valutazioni = [
        _giudizio("t3", "persona", ("bene", "bene", "bene"), manca=True),   # confermato: mancava
        _giudizio("t1", "modello", ("male", "bene", "bene"), manca=True),   # proposta: non conta
    ]
    gruppi = contenuti_mancanti(CONVERSAZIONI, valutazioni, {"che", "come", "quanto", "sono"})
    assert [(g["domanda"], g["volte"], g["perche"]) for g in gruppi] == [
        ("quanto costa un'arnia?", 1, {"conoscenza mancante": 1}),
        ("che ore sono?", 1, {"nel ripiego": 1}),
    ]
    assert all(g["sessione"] and g["turno"] for g in gruppi)
