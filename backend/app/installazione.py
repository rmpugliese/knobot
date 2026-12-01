"""Il controllo di un'installazione: cosa c'e' e cosa manca per rispondere.

    python -m backend.app.installazione controlla [--senza-modello]

Si lancia sul server, anche dentro il contenitore:

    docker compose exec knobot-perlconsulting python -m backend.app.installazione controlla

Una riga per voce. «ok» quando c'e'; «manca» quando manca qualcosa che
impedisce di rispondere, con cosa fare; «da fare» per cio' che non ferma il
chatbot ma va sistemato, come gli avvisi prima di pubblicare. Esce con 1 se
c'e' almeno un «manca».

Dei segreti dice il nome della variabile e se c'e', mai il valore.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import (
    PackMancante, ProfiloMancante, Settings, applica_profilo, cartella_dati, env_file,
    profili, _variabile,
)

_VARIABILE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
LOCALI = ("http://localhost", "http://127.0.0.1")


@dataclass(frozen=True)
class Voce:
    stato: str      # "ok", "manca" o "da fare"
    testo: str


def _scrivibile(cartella: Path) -> bool:
    return cartella.is_dir() and os.access(cartella, os.W_OK)


def voci(modello: bool = True) -> list[Voce]:
    """Le voci del controllo, in ordine. `modello=False` non chiama il
    servizio del modello (lo fa gia' chi chiede, o non c'e' la rete)."""
    fuori: list[Voce] = []
    config = Settings()

    # La cartella dati.
    dati = cartella_dati()
    if dati is None:
        fuori.append(Voce("ok", f"nessuna cartella dati (KNOBOT_DATI): il .env è {env_file()}"))
    else:
        for sotto in ("config", "pack", "logs"):
            cartella = dati / sotto
            if _scrivibile(cartella):
                fuori.append(Voce("ok", f"{cartella} si può scrivere"))
            else:
                fuori.append(Voce("manca", f"{cartella} non c'è o non si può scrivere: "
                                           f"sul server, la cartella montata deve essere dell'utente 1000 "
                                           f"(sudo chown -R 1000:1000 <cartella>)"))

    # Il cruscotto.
    if config.admin_utente and config.admin_password_hash and config.admin_segreto:
        fuori.append(Voce("ok", f"accesso al cruscotto per {config.admin_utente}"))
    else:
        fuori.append(Voce("manca", "l'accesso al cruscotto: si configura dalla prima configurazione, "
                                   "/admin/prima-configurazione"))

    # Il pack.
    try:
        pack = config.pack_path
    except PackMancante as exc:
        pack = None
        fuori.append(Voce("manca", f"il pack: {exc}"))
    if pack is not None:
        from .archivio import nome_pack
        from .pack import forma

        problemi = forma(pack)
        if problemi:
            fuori.extend(Voce("manca", f"il pack {nome_pack(pack)}: {p}") for p in problemi)
        else:
            fuori.append(Voce("ok", f"il pack {nome_pack(pack)} passa il controllo di forma"))
        try:
            from .avvisi import mancanti
            from .wiki.config import WikiConfig

            for m in mancanti(WikiConfig.load(pack / "pack.json"), config):
                fuori.append(Voce("da fare", f"prima di pubblicare: {m.testo}"))
        except (OSError, ValueError, KeyError):
            pass
        fuori.extend(_chiavi_del_pack(pack))

    # Il modello.
    nome = config.modello.strip()
    profilo_ok = False
    if not nome:
        fuori.append(Voce("manca", "il profilo del modello (MODELLO): si sceglie dalla pagina Modello"))
    else:
        try:
            applica_profilo(config)
            variabile = str(profili(config.modelli_file).get(nome, {}).get("chiave", "") or "")
            chiave = f", chiave in {variabile}" if variabile else ""
            fuori.append(Voce("ok", f"il profilo del modello {nome}{chiave}"))
            profilo_ok = True
        except ProfiloMancante as exc:
            fuori.append(Voce("manca", f"il profilo del modello: {exc}"))
    if modello and profilo_ok:
        from .admin.modello import prova

        esito = asyncio.run(prova(nome))
        if esito.get("ok"):
            fuori.append(Voce("ok", f"il modello risponde, in {esito.get('secondi', '?')} s"))
        else:
            fuori.append(Voce("manca", f"il modello non risponde: {esito.get('errore', '')}"))

    # Le installazioni.
    fuori.extend(_installazioni(config))

    # Il widget.
    if config.widget_path.is_file():
        fuori.append(Voce("ok", "il widget è compilato"))
    else:
        fuori.append(Voce("manca", f"il widget non è compilato ({config.widget_path}): "
                                   "npm --prefix widget run build"))
    return fuori


def _chiavi_del_pack(pack: Path) -> list[Voce]:
    """Le variabili che i server del pack chiedono (`${NOME}`): ci sono?"""
    file = pack / "mcp_servers.json"
    if not file.is_file():
        return []
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except ValueError:
        return []
    fuori = []
    for server in raw.get("servers", []):
        if not isinstance(server, dict) or server.get("enabled") is False:
            continue
        for nome in sorted(set(_VARIABILE.findall(json.dumps(server)))):
            if _variabile(nome):
                fuori.append(Voce("ok", f"la chiave {nome} del server {server.get('name', '?')}"))
            else:
                fuori.append(Voce("da fare", f"manca {nome}, la chiave del server {server.get('name', '?')}: "
                                             "si scrive dalla pagina Strumenti, e fino ad allora il server è spento"))
    return fuori


def _installazioni(config: Settings) -> list[Voce]:
    from .installations import InstallationRegistry

    registro = InstallationRegistry(config.installations_path)
    try:
        registro.load()
    except (OSError, ValueError, KeyError) as exc:
        return [Voce("manca", f"{config.installations_path} non si legge: {exc}")]
    attive = registro.active
    if not attive:
        return [Voce("manca", "nessuna installazione attiva: si crea dalla pagina Installazioni "
                              "o dalla prima configurazione")]
    fuori = []
    for i in attive:
        in_chiaro = [o for o in i.origins if o.startswith("http://") and not o.startswith(LOCALI)]
        if in_chiaro:
            fuori.append(Voce("da fare", f"l'installazione {i.name} ha origini senza https: {', '.join(in_chiaro)}"))
        else:
            fuori.append(Voce("ok", f"l'installazione {i.name}: {', '.join(i.origins)}"))
    return fuori


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "controlla":
        print(__doc__)
        return 2
    tutte = voci(modello="--senza-modello" not in argv)
    larghezza = max(len(v.stato) for v in tutte)
    for v in tutte:
        print(f"  {v.stato.ljust(larghezza)}  {v.testo}")
    mancano = sum(1 for v in tutte if v.stato == "manca")
    if mancano:
        print(f"\n{mancano} {'cosa manca' if mancano == 1 else 'cose mancano'}: il chatbot non può rispondere.")
        return 1
    print("\nC'è tutto per rispondere.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
