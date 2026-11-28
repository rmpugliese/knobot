#!/usr/bin/env python3
"""Genera un'installazione da incollare in installations.json.

    uv run python scripts/new_installation.py "Nome del sito" https://sito.it https://www.sito.it

Il token e' casuale e non e' un segreto: finira' nel sorgente di una pagina
pubblica. Serve a identificare l'installazione e a poterla revocare.
"""
from __future__ import annotations

import json
import re
import secrets
import sys


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2

    name = argv[1]
    origins = argv[2:]

    bad = [o for o in origins if not re.fullmatch(r"(\*\.|https?://)[^/\s]+", o)]
    if bad:
        print(f"Origini non valide: {', '.join(bad)}", file=sys.stderr)
        print("Attese come schema://host[:porta], senza percorso finale.", file=sys.stderr)
        return 2

    slug = re.sub(r"[^a-z0-9]+", "", name.lower())[:8] or "site"
    entry = {
        "token": f"knobot_{slug}_{secrets.token_urlsafe(24)}",
        "name": name,
        "origins": origins,
        "rate_limit_per_minute": 20,
        "pack": "default",
        "enabled": True,
    }

    print("Da aggiungere all'elenco \"installations\" di installations.json:\n")
    print(json.dumps(entry, indent=2, ensure_ascii=False))
    print("\nNello snippet del sito:\n")
    print(f'<script src="https://…/knobot.js" data-token="{entry["token"]}"></script>')
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
