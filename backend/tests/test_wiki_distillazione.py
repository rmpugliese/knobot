"""Stima, mappatura e ingest: le parti deterministiche.

Nessuna chiamata a un modello: si prova l'orchestrazione, che e' il codice che
abbiamo scritto noi, non il testo che produce gemma.
"""
from __future__ import annotations

from pathlib import Path

from app.wiki.config import WikiConfig
from app.wiki.ingest import (
    Esito,
    ordina_sorgenti,
    pagine_candidate,
    parse_pagine,
    pota_sezioni_non_citate,
)
from app.wiki.mapping import (
    Voce,
    controlla_mappa,
    mappa_racconti,
    parse_voci,
    render_mappa,
)
from app.wiki.page import Page
from tests.pacco import PACK

TIPI = {"entita/prodotto", "concetto", "entita/centro", "istituzionale"}


# ---------- mappatura ----------

def test_voci_valide_lette():
    voci, scarti = parse_voci(
        "- temozolomide | entita/prodotto | Temozolomide | Il chemioterapico standard\n"
        "- diagnosi | concetto | Diagnosi | Come si arriva alla diagnosi\n",
        TIPI,
    )
    assert [v.slug for v in voci] == ["temozolomide", "diagnosi"]
    assert voci[0].nome == "Temozolomide"
    assert scarti == []


def test_tipo_non_ammesso_scartato():
    """Il modello inventera' tipi: non devono entrare nella mappa."""
    voci, scarti = parse_voci("- x | entita/inventata | X | descrizione\n", TIPI)
    assert voci == []
    assert scarti and "non ammesso" in scarti[0]


def test_nessuna_e_una_risposta_valida():
    voci, scarti = parse_voci("NESSUNA", TIPI)
    assert voci == [] and scarti == []


def test_riga_malformata_segnalata_non_ignorata():
    _, scarti = parse_voci("- questa riga non ha i separatori\n", TIPI)
    assert scarti


def test_mappa_scritta_e_riletta(tmp_path: Path):
    voci = [
        Voce("temozolomide", "entita/prodotto", "Temozolomide", "Il chemioterapico"),
        Voce("diagnosi", "concetto", "Diagnosi", "Come si arriva alla diagnosi"),
    ]
    testo = render_mappa(voci, sorgenti=10)
    rilette, _ = parse_voci(testo, TIPI)
    assert {v.slug for v in rilette} == {"temozolomide", "diagnosi"}


def test_slug_ripetuto_nella_mappa():
    voci = [Voce("x", "concetto", "X", "a"), Voce("x", "concetto", "X bis", "b")]
    assert any("ripetuto" in p for p in controlla_mappa(voci))


# ---------- una pagina per sorgente ----------

def _righe(*titoli: str) -> list[tuple[object, dict]]:
    return [
        (None, {"slug": titolo.lower().replace(" ", "-"), "titolo": titolo})
        for titolo in titoli
    ]


def test_due_numeri_che_differiscono_per_l_anno_sono_due_pagine():
    """Il titolo accorciato per farne uno slug perdeva l'anno, ed era l'anno
    l'unica cosa che distingueva un numero dall'altro: sette numeri su quaranta
    non hanno mai avuto una pagina."""
    titoli = [
        f"Novita della Ricerca sul Glioblastoma nel Primo Bimestre {anno}"
        for anno in (2021, 2022, 2023)
    ]
    _, fusi, mappa = mappa_racconti(_righe(*titoli), "notiziario", 0.82, fondi=False)
    assert not fusi
    assert len(set(mappa.values())) == 3


def test_la_stessa_storia_pubblicata_due_volte_resta_una_pagina():
    righe = _righe(
        "La Storia di Ted",
        "Videoconferenza: La Storia di Ted",
    )
    _, fusi, mappa = mappa_racconti(righe, "testimonianza", 0.82)
    assert len(fusi) == 1
    assert len(set(mappa.values())) == 1


def test_due_storie_di_due_persone_non_si_fondono():
    righe = _righe(
        "La Storia di Ada e del suo Glioblastoma",
        "La Storia di Gianluca e del suo Glioblastoma",
    )
    _, fusi, mappa = mappa_racconti(righe, "testimonianza", 0.82)
    assert not fusi
    assert len(set(mappa.values())) == 2


# ---------- ordinamento ----------

def test_le_notizie_vanno_lette_dalla_piu_vecchia():
    """Se il documento del 2024 sul fallimento arrivasse prima di quello del
    2021, la wiki registrerebbe come attuale lo stato piu' vecchio."""
    righe = [
        (Path("novita-2024.md"), {"titolo": "Novità della Ricerca nel Quarto Bimestre 2024", "pubblicato": "2024-09-01"}),
        (Path("novita-2021.md"), {"titolo": "Novità della Ricerca nel Primo Bimestre 2021", "pubblicato": "2021-02-01"}),
        (Path("fondativo.md"), {"titolo": "Che cos'è il glioblastoma", "pubblicato": "2023-01-01"}),
    ]
    ordine = [p.stem for p in ordina_sorgenti(righe, ("novit.* ricerca",))]
    assert ordine == ["fondativo", "novita-2021", "novita-2024"]


# ---------- selezione delle pagine ----------

def test_pagine_candidate_per_sovrapposizione_lessicale():
    voci = [
        Voce("temozolomide", "entita/prodotto", "Temozolomide", ""),
        Voce("protonterapia", "concetto", "Protonterapia", ""),
        Voce("diagnosi", "concetto", "Diagnosi", ""),
    ]
    scelte = pagine_candidate(voci, "Il temozolomide viene somministrato dopo la diagnosi.", 3)
    slugs = [v.slug for v in scelte]
    assert "temozolomide" in slugs and "diagnosi" in slugs
    assert "protonterapia" not in slugs


def test_numero_di_pagine_limitato():
    voci = [Voce(f"pagina-{i}", "concetto", f"Pagina {i}", "") for i in range(10)]
    testo = " ".join(f"pagina {i}" for i in range(10))
    assert len(pagine_candidate(voci, testo, 3)) == 3


# ---------- risposta del modello ----------

RISPOSTA = """<<<PAGINA temozolomide>>>
---
nome: Temozolomide
tipo: entita/prodotto
aggiornata: 2026-09-13
fonti: [articolo-uno]
---

## In breve

Un chemioterapico.

## Che cos'è

Agisce sul DNA ([Articolo](https://sito.test/a/)).
<<<FINE>>>"""


def test_blocchi_estratti():
    pagine, problemi = parse_pagine(RISPOSTA)
    assert problemi == []
    assert len(pagine) == 1
    assert pagine[0].slug == "temozolomide"
    assert pagine[0].titoli_sezioni == ["In breve", "Che cos'è"]


def test_apertura_con_due_parentesi_accettata():
    """«<<<PAGINA x>>» e' un refuso del modello, non una pagina sbagliata."""
    pagine, problemi = parse_pagine(RISPOSTA.replace("temozolomide>>>", "temozolomide>>", 1))
    assert problemi == []
    assert [p.slug for p in pagine] == ["temozolomide"]
    assert pagine[0].titoli_sezioni == ["In breve", "Che cos'è"]


def test_nessuna_pagina_cambiata():
    pagine, problemi = parse_pagine("NESSUNA")
    assert pagine == [] and problemi == []


def test_risposta_senza_blocchi_e_un_problema():
    """Un modello che chiacchiera invece di produrre il formato non deve
    passare in silenzio."""
    _, problemi = parse_pagine("Certo! Ecco la pagina che mi hai chiesto.")
    assert problemi and "blocco" in problemi[0]


def test_blocco_senza_intestazione_segnalato():
    _, problemi = parse_pagine("<<<PAGINA x>>>\nsolo testo\n<<<FINE>>>")
    assert problemi and "intestazione" in problemi[0]


# ---------- potatura ----------

def test_sezione_facoltativa_senza_citazioni_viene_potata():
    """«Come è cambiato nel tempo» esiste solo quando c'è qualcosa da superare.
    Il modello la crea lo stesso: scartarla non perde nulla, rifiutare l'intera
    pagina perderebbe il lavoro buono accanto."""
    wiki = WikiConfig.load()
    page = Page.parse("x", """---
nome: X
tipo: entita/prodotto
fonti: [a]
---

# X

## Che cos'è

Testo ([A](https://sito.test/a/)).

## Come è cambiato nel tempo

Nessuna informazione disponibile.

## Collegate

[[radioterapia]]
""")
    assert page is not None
    potate = pota_sezioni_non_citate(page, wiki)
    assert potate == ["Come è cambiato nel tempo"]
    # «Collegate» e' obbligatoria e contiene rimandi, non fatti: non si pota.
    assert page.titoli_sezioni == ["Che cos'è", "Collegate"]


def test_una_sezione_obbligatoria_non_viene_mai_potata():
    wiki = WikiConfig.load()
    page = Page.parse("x", """---
nome: X
tipo: entita/prodotto
fonti: [a]
---

# X

## Che cos'è

Testo senza citazioni.
""")
    assert page is not None
    assert pota_sezioni_non_citate(page, wiki) == []
    assert "Che cos'è" in page.titoli_sezioni


# ---------- stima ----------

def test_stima_riporta_i_conteggi():
    from app.sources.config import SourcesConfig
    from app.sources.store import SourceStore
    from app.wiki.estimate import estimate

    store = SourceStore(SourcesConfig.load().output_dir)
    e = estimate(store, ("divulgativo",))
    assert e.sorgenti > 0
    assert e.parole > 0
    assert e.secondi > 0
    assert "ore" in e.render()


SORGENTI = [
    {
        "slug": "articolo",
        "url": "https://www.glioblastomamultiforme.it/articolo/",
        "titolo": "Articolo",
    },
    {
        "slug": "terapia-genetica-per-il-glioblastoma",
        "url": "https://www.glioblastomamultiforme.it/terapia-genetica-per-il-glioblastoma/",
        "titolo": "La Terapia Genetica per il Glioblastoma",
    },
]


def _riparatore():
    from app.wiki.collegamenti import Riparatore

    return Riparatore(SORGENTI, "https://www.glioblastomamultiforme.it")


def test_dominio_storpiato_viene_riparato():
    """Il collegamento arriva al modello gia' pronto da incollare, eppure
    capita che lo trascriva storpiato. Buttare via la pagina per un refuso
    sarebbe uno spreco; lasciarlo passare darebbe a una persona un link rotto."""
    corpo, fatte, arrese = _riparatore().ripara_testo(
        "Testo ([Articolo](https://www.glioblastomamultaggio.it/articolo/)).", "x"
    )
    assert len(fatte) == 1 and not arrese
    assert "https://www.glioblastomamultiforme.it/articolo/" in corpo


def test_schema_raddoppiato_viene_riparato():
    """«httpshttps://» ha l'host giusto e lo schema rotto: il controllo che
    guardava solo l'host non lo vedeva, e il link restava morto."""
    corpo, fatte, _ = _riparatore().ripara_testo(
        "Testo ([Articolo](httpshttps://www.glioblastomamultiforme.it/articolo/)).", "x"
    )
    assert len(fatte) == 1
    assert "(https://www.glioblastomamultiforme.it/articolo/)" in corpo


def test_slug_troncato_viene_riparato_dal_titolo():
    """Il guasto piu' frequente: lo slug si interrompe a meta'."""
    corpo, fatte, _ = _riparatore().ripara_testo(
        "Testo ([La Terapia Genetica per il Glioblastoma]"
        "(https://www.glioblastomamultiforme.it/terapia-genetica-per-il-glio)).",
        "x",
    )
    assert len(fatte) == 1
    assert "/terapia-genetica-per-il-glioblastoma/" in corpo


def test_un_dominio_davvero_estraneo_non_viene_riparato():
    """Wikipedia non e' un refuso: deve restare e farsi segnalare."""
    corpo, fatte, arrese = _riparatore().ripara_testo(
        "Testo ([Voce](https://it.wikipedia.org/wiki/Glioma)).", "x"
    )
    assert fatte == [] and arrese == []
    assert "wikipedia.org" in corpo


def test_titolo_irriconoscibile_non_si_indovina():
    """Un collegamento riparato male manda chi legge sull'articolo sbagliato,
    che e' peggio di un 404: nel dubbio si lascia decidere a una persona."""
    corpo, fatte, arrese = _riparatore().ripara_testo(
        "Testo ([Qualcosa di completamente diverso]"
        "(https://www.glioblastomamultiforme.it/zzz-non-esiste/)).",
        "x",
    )
    assert fatte == [] and len(arrese) == 1
    assert "zzz-non-esiste" in corpo


def test_rimando_interno_con_una_parola_saltata():
    from app.wiki.collegamenti import ripara_wikilinks

    corpo, fatte, arrese = ripara_wikilinks(
        "Vedi [[curarsi-regione]].", "x", {"curarsi-fuori-regione", "diagnosi"}
    )
    assert len(fatte) == 1 and not arrese
    assert "[[curarsi-fuori-regione]]" in corpo


# --- compressione: cio' che si verifica non e' la scrittura, e' l'invariante ---

def _testo(*citazioni: str) -> str:
    return " ".join(
        f"Un fatto ([Titolo {i}](https://www.glioblastomamultiforme.it/{c}/), 2021)."
        for i, c in enumerate(citazioni)
    )


def test_compressione_rifiuta_una_fonte_persa():
    """Perdere una citazione trasforma un fatto verificabile in
    un'affermazione scritta da un modello: e' cio' che questa wiki esiste per
    evitare, quindi si tiene l'originale."""
    from app.wiki.comprimi import verifica

    motivo = verifica(_testo("a", "b"), _testo("a"))
    assert "fonti perse" in motivo


def test_compressione_rifiuta_un_indirizzo_inventato():
    from app.wiki.comprimi import verifica

    motivo = verifica(_testo("a"), _testo("a", "inventato"))
    assert "inventati" in motivo


def test_compressione_accetta_due_citazioni_della_stessa_fonte_fuse_in_una():
    """Fondere due frasi che citano la stessa fonte e' esattamente il lavoro
    chiesto: la fonte resta, la ripetizione no."""
    from app.wiki.comprimi import verifica

    assert verifica(_testo("a", "a", "b"), _testo("a", "b")) == ""


def test_compressione_rifiuta_un_rimando_perso():
    from app.wiki.comprimi import verifica

    prima = _testo("a") + " [[temozolomide]] [[radioterapia]]"
    dopo = _testo("a") + " [[temozolomide]]"
    assert "rimandi persi" in verifica(prima, dopo)


def test_compressione_rifiuta_un_testo_non_piu_corto():
    from app.wiki.comprimi import verifica

    assert verifica(_testo("a"), _testo("a") + " in piu'") == "non piu' corta dell'originale"


def test_compressione_rifiuta_la_risposta_vuota():
    from app.wiki.comprimi import verifica

    assert verifica(_testo("a"), "   ") == "risposta vuota"


def test_per_approfondire_e_esente_dal_limite():
    """La sua lunghezza dipende da quante fonti ha la pagina: accorciarla
    significherebbe togliere a chi legge proprio i rimandi per approfondire."""
    from pathlib import Path

    from app.wiki.comprimi import sezioni_lunghe
    from app.wiki.config import WikiConfig

    wiki = WikiConfig.load(PACK / "pack.json")
    lungo = "x" * (wiki.caratteri_max_sezione + 100)
    page = Page.parse("x", f"""---
nome: X
tipo: concetto
fonti: [a]
---

# X

## Che cos'è

{lungo}

## Per approfondire

{lungo}
""")
    assert page is not None
    assert sezioni_lunghe(page, wiki) == ["Che cos'è"]


# ---------- aggiornare senza perdere ----------

def _pagina(fonti: list[str], *sezioni: tuple[str, str]) -> Page:
    from app.wiki.page import Section

    return Page(
        slug="speranza-coraggio", nome="Speranza e Coraggio", tipo="concetto",
        fonti=list(fonti), sezioni=[Section(t, c) for t, c in sezioni],
    )


INDIRIZZI = {
    "corso": "https://www.glioblastomamultiforme.it/parte-oggi-il-corso/",
    "faq": "https://www.glioblastomamultiforme.it/domande-frequenti/",
    "pesca": "https://www.glioblastomamultiforme.it/pesca-del-cuore-2026/",
}


def test_una_fonte_che_sparisce_dal_testo_e_una_perdita():
    """Alla prima prova sugli articoli di novembre 2026 il modello ha
    restituito la pagina con il pezzo nuovo dentro e un'intera sezione in
    meno, con le sue citazioni. Le fonti restavano in «Per approfondire», che
    compone il codice: a guardarla non mancava niente."""
    from app.wiki.ingest import citazioni_perse

    prima = _pagina(
        ["corso", "faq"],
        ("In breve", f"Supporto psicologico gratuito ([FAQ]({INDIRIZZI['faq']}), 2026)."),
        ("Come e' cambiato nel tempo",
         f"Formati 23 professionisti ([Corso]({INDIRIZZI['corso']}), 2025)."),
        ("Per approfondire",
         f"- [Corso]({INDIRIZZI['corso']})\n- [FAQ]({INDIRIZZI['faq']})"),
    )
    dopo = _pagina(
        ["corso", "faq", "pesca"],
        ("In breve",
         f"Supporto gratuito ([FAQ]({INDIRIZZI['faq']}), 2026); 5.820 euro dalla "
         f"Pesca del Cuore ([Pesca]({INDIRIZZI['pesca']}), 2026)."),
        ("Per approfondire",
         f"- [Corso]({INDIRIZZI['corso']})\n- [FAQ]({INDIRIZZI['faq']})"),
    )
    assert citazioni_perse(prima, dopo, INDIRIZZI) == [
        "le citazioni di corso",
        "la sezione «Come e' cambiato nel tempo»",
    ]


def test_fondere_due_frasi_della_stessa_fonte_non_e_perdere():
    """Il criterio e' il collegamento, non la frase: «fondere non e'
    accumulare» resta permesso."""
    from app.wiki.ingest import citazioni_perse

    url = INDIRIZZI["faq"]
    prima = _pagina(
        ["faq"],
        ("In breve", f"E' gratuito ([FAQ]({url}), 2026). E' online ([FAQ]({url}), 2026)."),
    )
    dopo = _pagina(["faq"], ("In breve", f"E' gratuito e online ([FAQ]({url}), 2026)."))
    assert citazioni_perse(prima, dopo, INDIRIZZI) == []


def test_una_fonte_mai_citata_nel_testo_non_si_puo_perdere():
    """Se stava solo in «Per approfondire», il testo non l'ha mai usata."""
    from app.wiki.ingest import citazioni_perse

    prima = _pagina(["corso"], ("Per approfondire", f"- [Corso]({INDIRIZZI['corso']})"))
    dopo = _pagina(["corso"], ("In breve", "Niente."))
    assert citazioni_perse(prima, dopo, INDIRIZZI) == []


def test_una_sezione_che_sparisce_e_una_perdita_anche_se_la_fonte_resta():
    """Il Navigator e' passato senza «Stato attuale»: la fonte di quella
    sezione era citata anche in «Che cos'e'», e guardando una fonte per volta
    non mancava niente. Con lei se n'era andato «la piattaforma e'
    totalmente gratuita»."""
    from app.wiki.ingest import citazioni_perse

    url = INDIRIZZI["faq"]
    prima = _pagina(
        ["faq"],
        ("Che cos'e'", f"Una piattaforma ([FAQ]({url}), 2025)."),
        ("Stato attuale", f"E' totalmente gratuita ([FAQ]({url}), 2025)."),
    )
    dopo = _pagina(["faq"], ("Che cos'e'", f"Una piattaforma ([FAQ]({url}), 2025)."))
    assert citazioni_perse(prima, dopo, INDIRIZZI) == ["la sezione «Stato attuale»"]


def test_si_riprova_quando_sbaglia_il_modello_non_quando_manca_la_pagina():
    """Ogni chiamata e' indipendente: sugli articoli di novembre 2026 la
    pagina buona del Navigator e' uscita alla terza prova. Ma una sorgente
    senza nessuna pagina pertinente nella mappa resta tale, a riprovarla."""
    from app.wiki.cli import _ritentabile

    sbagliata = Esito(sorgente="x", problemi=["il modello non ha prodotto alcun blocco"])
    rifiutata = Esito(sorgente="x", problemi=["p: scrittura rifiutata, toglieva ..."])
    scritta = Esito(sorgente="x", pagine=["p"])
    saltata = Esito(sorgente="x", saltata="nessuna pagina pertinente nella mappa")
    invariata = Esito(sorgente="x")
    assert _ritentabile(sbagliata) and _ritentabile(rifiutata)
    assert not _ritentabile(scritta)
    assert not _ritentabile(saltata)
    assert not _ritentabile(invariata)


# ---------- cio' che i prompt sanno del dominio, lo dice il pack ----------

def test_senza_indicazioni_del_pack_la_mappa_usa_i_testi_neutri():
    """Un pack vuoto deve funzionare: ogni pezzo di redazione e' facoltativo."""
    from app.wiki.prompts import (
        CONCETTI_NEUTRI, ENTITA_NEUTRE, NON_SONO_PAGINE_NEUTRE, OPERA_NEUTRA,
        mappatura_sistema,
    )

    entita = mappatura_sistema("entita", "", "", "")
    assert ENTITA_NEUTRE in entita and NON_SONO_PAGINE_NEUTRE in entita
    assert OPERA_NEUTRA in entita
    assert CONCETTI_NEUTRI in mappatura_sistema("concetti", "", "", "")


def test_le_indicazioni_del_pack_prendono_il_posto_di_quelle_neutre():
    from app.wiki.prompts import ENTITA_NEUTRE, mappatura_sistema

    testo = mappatura_sistema("entita", "un'opera di prova", "ESEMPI DEL PACK", "ESCLUSIONI")
    assert "un'opera di prova" in testo
    assert "ESEMPI DEL PACK" in testo and "ESCLUSIONI" in testo
    assert ENTITA_NEUTRE not in testo


def test_il_pack_dichiara_la_redazione_per_famiglia():
    wiki = WikiConfig.load(PACK / "pack.json")
    assert wiki.redazione.opera
    assert wiki.family_of("testimonianza").redazione
    # Chi non la dichiara usa la redazione del motore.
    assert not wiki.family_of("concetto").redazione


def test_lo_scheletro_porta_la_traccia_delle_sezioni():
    from app.wiki.prompts import scheletro

    testo = scheletro(["In breve", "Le notizie"], {"Le notizie": "- **Titolo** — ..."})
    assert "## In breve\n\n..." in testo
    assert "## Le notizie\n\n- **Titolo** — ..." in testo


def test_un_indirizzo_con_la_data_e_valido_cosi_com_e():
    """Un sito che mette la data prima dello slug: l'indirizzo vero non va
    «riparato», e uno con la data sbagliata torna su quello vero."""
    from app.wiki.collegamenti import Riparatore

    r = Riparatore(
        [{"slug": "notizia", "url": "https://www.sito.test/2024/12/25/notizia/", "titolo": "La notizia del giorno"}],
        "https://www.sito.test",
    )
    vero = "Testo ([La notizia del giorno](https://www.sito.test/2024/12/25/notizia/))."
    corpo, fatte, arrese = r.ripara_testo(vero, "x")
    assert corpo == vero and fatte == [] and arrese == []

    corpo, fatte, _ = r.ripara_testo(
        "Testo ([La notizia del giorno](https://www.sito.test/2023/01/01/notizia/)).", "x"
    )
    assert len(fatte) == 1
    assert "(https://www.sito.test/2024/12/25/notizia/)" in corpo
