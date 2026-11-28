"""L'invio dell'email, via SMTP o in una cartella.

Le credenziali stanno nel `.env` (SMTP_*). Con `SMTP_HOST=cartella` le email
non partono: si scrivono come file `.eml` accanto al registro, per provare il
giro intero in sviluppo senza un server di posta.

Il corpo contiene i campi del modulo, in ordine, e niente della
conversazione: parte cio' che la persona ha visto e confermato.
"""
from __future__ import annotations

import asyncio
import smtplib
import ssl
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, format_datetime, make_msgid
from pathlib import Path
from typing import Any

from .campi import Campo

CARTELLA = "cartella"

# Nel modulo le etichette parlano a chi scrive («Il tuo nome»); nell'email
# le legge chi risponde.
PER_CHI_LEGGE = {"nome": "Nome", "email": "Email", "consenso": "Consenso alla risposta"}


class InvioFallito(RuntimeError):
    pass


def componi(
    *, mittente: str, destinatario: str, prefisso: str, campi: tuple[Campo, ...],
    valori: dict[str, str], chatbot: str,
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((chatbot, mittente))
    msg["To"] = destinatario
    msg["Reply-To"] = formataddr((valori.get("nome", ""), valori["email"]))
    oggetto = valori.get("oggetto", "")
    msg["Subject"] = f"{prefisso} {oggetto}".strip() if prefisso else oggetto
    msg["Date"] = format_datetime(datetime.now(timezone.utc))
    msg["Message-ID"] = make_msgid(domain=mittente.rpartition("@")[2] or None)
    righe = [f"Un messaggio scritto da {valori.get('nome', '')} con il chatbot {chatbot}.", ""]
    for c in campi:
        if c.nome in ("oggetto", "messaggio") or c.nome not in valori:
            continue
        righe.append(f"{PER_CHI_LEGGE.get(c.nome, c.etichetta)}: {valori[c.nome]}")
    righe += ["", "Messaggio:", "", valori.get("messaggio", ""), "",
              "Per rispondere, rispondi a questa email: va a chi ha scritto."]
    msg.set_content("\n".join(righe))
    return msg


def _smtp(msg: EmailMessage, config: Any) -> None:
    contesto = ssl.create_default_context()
    porta = int(config.smtp_port)
    if porta == 465:
        server = smtplib.SMTP_SSL(config.smtp_host, porta, timeout=30, context=contesto)
    else:
        server = smtplib.SMTP(config.smtp_host, porta, timeout=30)
    with server:
        if porta != 465:
            server.ehlo()
            if server.has_extn("starttls"):
                server.starttls(context=contesto)
                server.ehlo()
        if config.smtp_utente:
            server.login(config.smtp_utente, config.smtp_password)
        server.send_message(msg)


async def manda(msg: EmailMessage, config: Any, cartella: Path) -> str:
    """Manda, o scrive nella cartella. Restituisce dove e' finita."""
    if not config.smtp_host:
        raise InvioFallito("la posta non è configurata: manca SMTP_HOST nel .env")
    if config.smtp_host == CARTELLA:
        cartella.mkdir(parents=True, exist_ok=True)
        nome = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + f"-{uuid.uuid4().hex[:6]}.eml"
        (cartella / nome).write_bytes(bytes(msg))
        return str(cartella / nome)
    try:
        await asyncio.to_thread(_smtp, msg, config)
    except (smtplib.SMTPException, OSError) as exc:
        raise InvioFallito(f"il server di posta non ha accettato il messaggio ({type(exc).__name__})") from exc
    return msg["To"]
