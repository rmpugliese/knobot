"""Comandi del cruscotto.

    python -m backend.app.admin password   le righe del .env per l'accesso
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys

from .sicurezza import hash_password


def password() -> int:
    utente = input("nome dell'amministratore: ").strip()
    if not utente:
        print("serve un nome", file=sys.stderr)
        return 1
    prima = getpass.getpass("password: ")
    if len(prima) < 12:
        print("almeno 12 caratteri: protegge conversazioni di pazienti", file=sys.stderr)
        return 1
    if getpass.getpass("ripetila: ") != prima:
        print("le due password non coincidono", file=sys.stderr)
        return 1
    print("\nMetti queste righe nel .env e riavvia il backend:\n")
    print(f"ADMIN_UTENTE={utente}")
    print(f"ADMIN_PASSWORD_HASH={hash_password(prima)}")
    print(f"ADMIN_SEGRETO={secrets.token_hex(32)}")
    print("\nADMIN_SEGRETO firma le sessioni: cambiarlo disconnette tutti.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.app.admin")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("password", help="le righe del .env per l'accesso al cruscotto")
    args = parser.parse_args(argv)
    if args.comando == "password":
        return password()
    return 1


if __name__ == "__main__":
    sys.exit(main())
