"""Un server MCP minimo, per provare che aggiungerne uno costa una voce.

Serve a due cose e a nient'altro: dimostrare che il registro accoglie un
server nuovo senza toccare il codice, ed esercitare il trasporto stdio, che
il server delle sperimentazioni — che parla SSE — non tocca mai.

    python scripts/mcp_esempio.py

Si dichiara in `mcp_servers.json` con `"transport": "stdio"`. Resta spento:
e' un promemoria, non un servizio.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

server = MCPServer("esempio")


@server.tool()
def conta_lettere(parola: str) -> str:
    """Conta le lettere di una parola. Esiste per essere chiamato in una prova."""
    return f'"{parola}" ha {len(parola)} lettere.'


if __name__ == "__main__":
    server.run()
