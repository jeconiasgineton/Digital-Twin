"""Credenciais de integração por cliente, com rotação.

Cada cliente (WMS, integrador, teste) tem uma ou duas credenciais ativas. Só o hash SHA-256 do
token fica na configuração do servidor; o token em si é mostrado uma única vez, na geração.

Rotação sem parar a integração:
  1. gerar um novo token para o cliente e adicionar o hash dele junto do atual;
  2. o cliente passa a usar o novo token;
  3. remover o hash antigo da configuração.

Configuração (variável WD_INTEGRATION_CLIENTS, JSON):
  {"wms-armazem-demo": ["<sha256 da credencial atual>", "<sha256 da próxima>"]}

WD_INTEGRATION_TOKEN continua aceito como cliente único "legacy", para não quebrar implantações antigas.
"""

import hashlib
import hmac
import json
import re
import secrets
import sys
from collections.abc import Mapping

CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,49}$")
HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
MAX_CREDENTIALS_PER_CLIENT = 2
LEGACY_CLIENT_ID = "legacy"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def parse_clients(raw: str | None) -> dict[str, list[str]]:
    """Lê WD_INTEGRATION_CLIENTS. Valor vazio ou ausente significa nenhum cliente."""
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"WD_INTEGRATION_CLIENTS não é JSON válido: {error}") from error
    if not isinstance(data, dict):
        raise ValueError("WD_INTEGRATION_CLIENTS deve ser um objeto {cliente: [hashes]}")
    clients: dict[str, list[str]] = {}
    for client_id, hashes in data.items():
        if not CLIENT_ID_PATTERN.match(client_id):
            raise ValueError(f"identificador de cliente inválido: {client_id!r}")
        if not isinstance(hashes, list) or not 1 <= len(hashes) <= MAX_CREDENTIALS_PER_CLIENT:
            raise ValueError(
                f"cliente {client_id!r} precisa de 1 a {MAX_CREDENTIALS_PER_CLIENT} hashes"
            )
        for item in hashes:
            if not isinstance(item, str) or not HASH_PATTERN.match(item):
                raise ValueError(f"cliente {client_id!r} tem hash inválido (esperado SHA-256 em hex)")
        clients[client_id] = list(hashes)
    return clients


def authenticate(supplied: str, clients: Mapping[str, list[str]]) -> str | None:
    """Devolve o id do cliente dono da credencial, ou None. Compara em tempo constante."""
    if not supplied:
        return None
    digest = hash_token(supplied)
    matched: str | None = None
    for client_id, hashes in clients.items():
        for stored in hashes:
            # Percorre tudo, sem sair cedo, para não vazar em qual posição o hash bateu.
            if hmac.compare_digest(digest, stored):
                matched = client_id
    return matched


def _main(argv: list[str]) -> int:
    """Gera uma credencial: python -m app.auth new --client <id>"""
    if len(argv) != 3 or argv[0] != "new" or argv[1] != "--client":
        print("uso: python -m app.auth new --client <id>", file=sys.stderr)
        return 2
    client_id = argv[2]
    if not CLIENT_ID_PATTERN.match(client_id):
        print(f"identificador de cliente inválido: {client_id!r}", file=sys.stderr)
        return 2
    token = generate_token()
    print("Token (guarde no cliente; não será mostrado de novo):")
    print(token)
    print()
    print("Hash (adicione a WD_INTEGRATION_CLIENTS):")
    print(json.dumps({client_id: [hash_token(token)]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
