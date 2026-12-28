import json

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.auth import authenticate, generate_token, hash_token, parse_clients
from app.layout import Layout
from tests.conftest import LAYOUT, FakeClock

ADMIN = {"X-Admin-Token": "admin-secret"}


def _headers(token: str) -> dict[str, str]:
    return {"X-Integration-Token": token}


def _app(**kwargs):
    return create_app(
        layout=Layout.from_dict(LAYOUT),
        clock=FakeClock(),
        run_ticker=False,
        admin_token="admin-secret",
        **kwargs,
    )


def test_hash_is_sha256_hex_and_does_not_contain_token():
    token = "segredo-de-teste"
    stored = hash_token(token)
    assert len(stored) == 64
    assert token not in stored


def test_generated_tokens_are_distinct_and_long_enough():
    first, second = generate_token(), generate_token()
    assert first != second
    assert len(first) >= 40


def test_parse_clients_accepts_empty_and_valid_config():
    assert parse_clients(None) == {}
    assert parse_clients("   ") == {}
    raw = json.dumps({"wms-a": [hash_token("x")], "wms-b": [hash_token("y"), hash_token("z")]})
    assert set(parse_clients(raw)) == {"wms-a", "wms-b"}


@pytest.mark.parametrize("raw", [
    "{nao-json",
    "[]",
    json.dumps({"Cliente Com Espaco": [hash_token("x")]}),
    json.dumps({"wms": []}),
    json.dumps({"wms": [hash_token("a"), hash_token("b"), hash_token("c")]}),
    json.dumps({"wms": ["texto-puro-nao-hash"]}),
])
def test_parse_clients_rejects_invalid_config(raw):
    with pytest.raises(ValueError):
        parse_clients(raw)


def test_authenticate_identifies_client_and_rejects_unknown_token():
    clients = {"wms-a": [hash_token("token-a")], "wms-b": [hash_token("token-b")]}
    assert authenticate("token-a", clients) == "wms-a"
    assert authenticate("token-b", clients) == "wms-b"
    assert authenticate("token-c", clients) is None
    assert authenticate("", clients) is None


def test_rotation_accepts_old_and_new_credential_until_old_is_removed():
    old, new = hash_token("antigo"), hash_token("novo")
    overlap = {"wms": [old, new]}
    assert authenticate("antigo", overlap) == "wms"
    assert authenticate("novo", overlap) == "wms"

    after_rotation = {"wms": [new]}
    assert authenticate("antigo", after_rotation) is None
    assert authenticate("novo", after_rotation) == "wms"


def test_api_accepts_per_client_credential_and_rejects_others():
    app = _app(integration_clients={"wms-a": [hash_token("token-a")]})
    with TestClient(app) as client:
        ok = client.get("/integrations/events", headers=_headers("token-a"))
        assert ok.status_code == 200
        assert client.get("/integrations/events", headers=_headers("errado")).status_code == 401
        assert client.get("/integrations/events").status_code == 401


def test_api_stays_closed_without_any_client_configured():
    app = _app()
    with TestClient(app) as client:
        assert client.get("/integrations/events", headers=_headers("qualquer")).status_code == 401


def test_legacy_single_token_still_works():
    app = _app(integration_token="legado")
    with TestClient(app) as client:
        assert client.get("/integrations/events", headers=_headers("legado")).status_code == 200


def test_rotation_through_api_keeps_integration_working():
    old_token, new_token = generate_token(), generate_token()
    app = _app(integration_clients={"wms": [hash_token(old_token), hash_token(new_token)]})
    with TestClient(app) as client:
        assert client.get("/integrations/events", headers=_headers(old_token)).status_code == 200
        assert client.get("/integrations/events", headers=_headers(new_token)).status_code == 200

    app = _app(integration_clients={"wms": [hash_token(new_token)]})
    with TestClient(app) as client:
        assert client.get("/integrations/events", headers=_headers(old_token)).status_code == 401
        assert client.get("/integrations/events", headers=_headers(new_token)).status_code == 200


def test_admin_token_is_not_accepted_as_integration_credential():
    app = _app(integration_clients={"wms": [hash_token("token-a")]})
    with TestClient(app) as client:
        response = client.get("/integrations/events", headers={"X-Integration-Token": "admin-secret"})
        assert response.status_code == 401
        assert client.get("/supervisor/zones", headers=ADMIN).status_code == 200


def test_ingest_works_with_client_credential():
    app = _app(integration_clients={"wms": [hash_token("token-a")]})
    body = {"tasks": [{
        "external_id": "W-1", "origin_zone": "RES-A", "destination_zone": "DOC-1",
        "equipment_type": "forklift", "priority": 4,
    }]}
    with TestClient(app) as client:
        response = client.post("/integrations/tasks", json=body, headers=_headers("token-a"))
        assert response.status_code == 200
        assert response.json()["created"] == ["W-1"]
