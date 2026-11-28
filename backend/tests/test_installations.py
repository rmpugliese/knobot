"""Vincolo ai nomi DNS.

E' qui che si perdono i pomeriggi: www e non-www sono origini diverse, come
http e https. La specifica lo dice, e questi test lo tengono vero.
"""
from __future__ import annotations

from app.installations import Installation


def inst(*origins: str) -> Installation:
    return Installation(token="t", name="n", origins=origins)


def test_origine_esatta():
    i = inst("https://esempio.it")
    assert i.allows("https://esempio.it")


def test_www_e_non_www_sono_origini_diverse():
    i = inst("https://esempio.it")
    assert not i.allows("https://www.esempio.it")
    assert inst("https://esempio.it", "https://www.esempio.it").allows("https://www.esempio.it")


def test_http_e_https_sono_origini_diverse():
    i = inst("https://esempio.it")
    assert not i.allows("http://esempio.it")


def test_porta_diversa():
    i = inst("http://localhost:5173")
    assert i.allows("http://localhost:5173")
    assert not i.allows("http://localhost:3000")


def test_barra_finale_e_maiuscole_non_contano():
    i = inst("https://Esempio.it")
    assert i.allows("https://esempio.it/")


def test_jolly_di_sottodominio():
    i = inst("*.esempio.it")
    assert i.allows("https://staging.esempio.it")
    assert i.allows("http://prova.esempio.it")


def test_il_jolly_non_copre_il_dominio_nudo():
    i = inst("*.esempio.it")
    assert not i.allows("https://esempio.it")


def test_il_jolly_vale_per_un_solo_livello():
    i = inst("*.esempio.it")
    assert not i.allows("https://a.b.esempio.it")


def test_il_jolly_non_e_un_suffisso_qualsiasi():
    """Il caso pericoloso: un dominio che finisce come il nostro senza esserlo."""
    i = inst("*.esempio.it")
    assert not i.allows("https://cattivoesempio.it")
    assert not i.allows("https://staging.esempio.it.altro.com")


def test_origine_assente():
    assert not inst("https://esempio.it").allows(None)
    assert not inst("https://esempio.it").allows("")
