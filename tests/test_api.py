import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from jsonschema import Draft4Validator, FormatChecker
from openapi_spec_validator import validate_spec
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.repository import Repository, eventos, idempotencia, produtos

pytestmark = pytest.mark.integration
BASE = "/api/v1"
SPEC = json.loads(Path("app/openapi.json").read_text())


def write(client, path, body, key=None, method="POST", **kwargs):
    headers = {"Idempotency-Key": str(key or uuid4()), **kwargs.pop("headers", {})}
    return client.request(method, BASE + path, json=body, headers=headers, **kwargs)


def fixture_product(client):
    origin = write(
        client, "/locais", {"codigo": "FAB-01", "nome": "Fábrica", "tipo": "FABRICA"}
    ).json()
    destination = write(
        client, "/locais", {"codigo": "CD-01", "nome": "Centro", "tipo": "CENTRO_DISTRIBUICAO"}
    ).json()
    product = write(
        client,
        "/produtos",
        {"codigoRastreio": "PRD-01", "nome": "Motor", "localInicialId": origin["id"]},
    ).json()
    assert "id" in product, product
    return origin, destination, product


def plan(client, product, destination):
    return write(
        client,
        f"/produtos/{product['id']}/destino",
        {"destinoId": destination["id"], "versaoEsperada": product["versao"]},
        method="PUT",
    )


def assert_schema(schema_name, body):
    # OpenAPI 3.0 usa nullable; o JSON Schema draft 4 usa o tipo null.
    def normalize(node):
        if isinstance(node, list):
            return [normalize(value) for value in node]
        if not isinstance(node, dict):
            return node
        result = {key: normalize(value) for key, value in node.items() if key != "nullable"}
        if node.get("nullable") and "type" in result:
            result["type"] = [result["type"], "null"]
        return result

    spec = normalize(SPEC)
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": spec["components"]}
    Draft4Validator(schema, format_checker=FormatChecker()).validate(body)


def test_ct001_a_ct012_jornada_completa_e_contrato(client):
    validate_spec(SPEC)
    origin, destination, product = fixture_product(client)
    product_id = product["id"]
    assert_schema("Produto", product)
    assert_schema("Local", client.get(BASE + "/locais/" + origin["id"]).json())
    assert_schema("PaginaLocais", client.get(BASE + "/locais").json())
    assert client.get(BASE + "/produtos/" + product_id).json() == product
    planned = plan(client, product, destination).json()
    assert planned["localAtualId"] == origin["id"]
    departure_body = {
        "tipo": "SAIDA",
        "ocorridoEm": datetime.now(UTC).isoformat(),
        "versaoEsperada": 2,
    }
    key = uuid4()
    departure = write(client, f"/produtos/{product_id}/movimentacoes", departure_body, key)
    assert departure.status_code == 201, departure.text
    assert_schema("Movimentacao", departure.json())
    assert client.get(departure.headers["Location"]).json() == departure.json()
    transit = client.get(BASE + f"/produtos/{product_id}/rastreamento").json()
    assert transit["produto"]["localAtualId"] is None
    assert transit["produto"]["ultimoLocalConfirmadoId"] == origin["id"]
    assert transit["produto"]["proximoDestinoId"] == destination["id"]
    assert (
        client.get(BASE + "/produtos", params={"localAtualId": origin["id"]}).json()["items"] == []
    )
    arrival = write(
        client,
        f"/produtos/{product_id}/movimentacoes",
        {"tipo": "CHEGADA", "ocorridoEm": datetime.now(UTC).isoformat(), "versaoEsperada": 3},
    )
    assert arrival.status_code == 201
    replay = write(
        client,
        f"/produtos/{product_id}/movimentacoes",
        dict(reversed(list(departure_body.items()))),
        key,
    )
    assert replay.json() == departure.json()
    assert replay.status_code == departure.status_code
    assert replay.headers["Location"] == departure.headers["Location"]
    tracking = client.get(BASE + f"/produtos/{product_id}/rastreamento").json()
    assert_schema("Rastreamento", tracking)
    assert tracking["produto"]["versao"] == 4
    assert tracking["produto"]["localAtualId"] == destination["id"]
    assert tracking["produto"]["proximoDestinoId"] is None
    assert tracking["ultimaMovimentacao"] == arrival.json()
    history = client.get(BASE + f"/produtos/{product_id}/movimentacoes").json()
    assert_schema("PaginaMovimentacoes", history)
    assert [e["tipo"] for e in history["items"]] == [
        "CADASTRO",
        "DESTINO_ALTERADO",
        "SAIDA",
        "CHEGADA",
    ]
    assert all(e["responsavelId"] == "admin" for e in history["items"])
    filtered = client.get(
        BASE + "/produtos", params={"codigoRastreio": "PRD-01", "status": "NO_LOCAL"}
    )
    assert_schema("PaginaProdutos", filtered.json())
    assert filtered.json()["totalItems"] == 1


def test_ct004_noop_remocao_versao_e_estado(client):
    origin, destination, product = fixture_product(client)
    path = f"/produtos/{product['id']}/destino"
    assert plan(client, product, origin).status_code == 422
    assert (
        write(
            client, path, {"destinoId": str(uuid4()), "versaoEsperada": 1}, method="PUT"
        ).status_code
        == 404
    )
    planned = plan(client, product, destination).json()
    noop = plan(client, planned, destination).json()
    assert noop == planned
    assert plan(client, product, destination).json()["code"] == "VERSAO_CONFLITANTE"
    cleared = write(client, path, {"destinoId": None, "versaoEsperada": 2}, method="PUT").json()
    assert cleared["versao"] == 3
    assert cleared["proximoDestinoId"] is None
    hist = client.get(BASE + f"/produtos/{product['id']}/movimentacoes").json()["items"]
    assert len(hist) == 3
    assert hist[-1]["destinoAnteriorId"] == destination["id"]


def test_permissoes_autenticacao_antes_de_replay_e_validacao(client):
    body = {"codigo": "FAB-01", "nome": "Fábrica", "tipo": "FABRICA"}
    key = uuid4()
    assert write(client, "/locais", body, key).status_code == 201
    client.headers["Authorization"] = "Bearer consulta"
    assert client.get(BASE + "/locais").status_code == 200
    assert write(client, "/locais", body, key).status_code == 403
    assert write(client, "/produtos", {}).status_code == 403
    client.headers["Authorization"] = "Bearer operador"
    assert write(client, "/locais", body).status_code == 403
    client.headers["Authorization"] = "Bearer expirado"
    response = write(client, "/locais", body, key)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert_schema("Erro", response.json())


@pytest.mark.parametrize(
    "params", [{"page": 0}, {"pageSize": 101}, {"desconhecido": "x"}, {"status": "ERRADO"}]
)
def test_consultas_invalidas_retorna_400(client, params):
    assert client.get(BASE + "/produtos", params=params).status_code == 400


def test_filtros_paginacao_vazios_intervalo_e_evento_de_outro_produto(client):
    origin, _, product = fixture_product(client)
    page = client.get(
        BASE + "/locais", params={"tipo": "FABRICA", "codigo": "FAB-01", "pageSize": 1}
    ).json()
    assert page["items"][0]["id"] == origin["id"]
    empty = client.get(BASE + "/locais", params={"codigo": "AUSENTE"}).json()
    assert empty["items"] == [] and empty["totalPages"] == 0
    hist_path = BASE + f"/produtos/{product['id']}/movimentacoes"
    assert (
        client.get(
            hist_path, params={"de": "2026-02-01T00:00:00Z", "ate": "2026-01-01T00:00:00Z"}
        ).status_code
        == 400
    )
    event = client.get(hist_path).json()["items"][0]
    assert (
        client.get(
            hist_path, params={"de": event["ocorridoEm"], "ate": event["ocorridoEm"]}
        ).json()["totalItems"]
        == 1
    )
    assert client.get(BASE + f"/produtos/{uuid4()}/movimentacoes/{event['id']}").status_code == 404
    assert client.delete(hist_path + "/" + event["id"]).status_code == 405


def test_limites_entrada_codigo_duplicado_e_idempotencia(client):
    body = {"codigo": "FAB-01", "nome": "Fábrica", "tipo": "FABRICA"}
    assert client.post(BASE + "/locais", json=body).status_code == 400
    key = uuid4()
    assert write(client, "/locais", body, key).status_code == 201
    assert write(client, "/locais", body).json()["code"] == "CODIGO_DUPLICADO"
    assert (
        write(client, "/locais", {**body, "nome": "Outro"}, key).json()["code"]
        == "CHAVE_REUTILIZADA"
    )
    assert write(client, "/locais", {**body, "responsavelId": "forjado"}).status_code == 400
    assert (
        client.post(
            BASE + "/locais", content="{}", headers={"Content-Type": "text/plain"}
        ).status_code
        == 415
    )
    assert (
        client.post(
            BASE + "/locais", content="x" * 16385, headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )
    assert (
        client.post(
            BASE + "/locais", content='{"nome":NaN}', headers={"Content-Type": "application/json"}
        ).status_code
        == 400
    )
    for route in [BASE + "/inexistente", BASE + "/locais/not-uuid", "/health/live"]:
        response = client.get(route)
        assert response.headers["X-Correlation-Id"]


def test_datas_e_transicoes_invalidas(client):
    _, destination, product = fixture_product(client)
    path = f"/produtos/{product['id']}/movimentacoes"
    body = {"tipo": "SAIDA", "ocorridoEm": datetime.now(UTC).isoformat(), "versaoEsperada": 1}
    assert write(client, path, body).json()["code"] == "ESTADO_INVALIDO"
    assert write(client, path, {**body, "tipo": "CHEGADA"}).status_code == 409
    plan(client, product, destination)
    assert (
        write(
            client, path, {**body, "versaoEsperada": 2, "ocorridoEm": "2020-01-01T00:00:00Z"}
        ).status_code
        == 422
    )
    assert (
        write(
            client,
            path,
            {
                **body,
                "versaoEsperada": 2,
                "ocorridoEm": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            },
        ).status_code
        == 422
    )
    departure = write(client, path, {**body, "versaoEsperada": 2})
    assert departure.status_code == 201
    assert (
        write(
            client,
            f"/produtos/{product['id']}/destino",
            {"destinoId": None, "versaoEsperada": 3},
            method="PUT",
        ).status_code
        == 409
    )


def test_falha_entre_estado_evento_idempotencia_reverte_tudo(client, engine, monkeypatch):
    origin, destination, product = fixture_product(client)
    original = Repository.acrescentar_evento

    def fail(self, event):
        original(self, event)
        raise RuntimeError("Falha injetada após inserir histórico")

    key = uuid4()
    with monkeypatch.context() as patcher:
        patcher.setattr(Repository, "acrescentar_evento", fail)
        response = write(
            client,
            f"/produtos/{product['id']}/destino",
            {"destinoId": destination["id"], "versaoEsperada": 1},
            key,
            method="PUT",
        )
    assert response.status_code == 500
    assert client.get(BASE + f"/produtos/{product['id']}").json() == product
    with engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(eventos)) == 1
        assert (
            db.scalar(
                select(func.count()).select_from(idempotencia).where(idempotencia.c.chave == key)
            )
            == 0
        )
    # A mesma chave continua utilizável depois de uma transação abortada.
    assert (
        write(
            client,
            f"/produtos/{product['id']}/destino",
            {"destinoId": destination["id"], "versaoEsperada": 1},
            key,
            method="PUT",
        ).status_code
        == 200
    )


def test_rollback_cadastro_e_resposta_idempotente(client, engine, monkeypatch):
    origin, _, _ = fixture_product(client)

    def fail(self, **dados):
        raise RuntimeError("Falha antes do commit")

    with monkeypatch.context() as patcher:
        patcher.setattr(Repository, "salvar_resposta", fail)
        response = write(
            client,
            "/produtos",
            {"codigoRastreio": "PRD-FAIL", "nome": "Teste", "localInicialId": origin["id"]},
        )
    assert response.status_code == 500
    with engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(produtos)) == 1
        assert db.scalar(select(func.count()).select_from(eventos)) == 1


def test_duas_escritas_mesma_versao_e_reenvio_concorrente(client, engine):
    _, destination, product = fixture_product(client)
    barrier = Barrier(2)
    path = f"/produtos/{product['id']}/destino"
    body = {"destinoId": destination["id"], "versaoEsperada": 1}

    def concurrent(key):
        barrier.wait(timeout=5)
        return write(client, path, body, key, method="PUT")

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(concurrent, [uuid4(), uuid4()]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert next(r for r in responses if r.status_code == 409).json()["code"] == "VERSAO_CONFLITANTE"
    key = uuid4()
    body = {"destinoId": None, "versaoEsperada": 2}
    barrier.reset()
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(concurrent, [key, key]))
    assert any(r.status_code == 200 for r in responses)
    for r in responses:
        assert r.status_code == 200 or r.json()["code"] == "OPERACAO_EM_ANDAMENTO"
    replay = write(client, path, body, key, method="PUT")
    assert replay.json() == next(r.json() for r in responses if r.status_code == 200)
    with engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(eventos)) == 3


def test_chave_expirada_pode_ser_reutilizada(client, engine):
    key = uuid4()
    body = {"codigo": "FAB-EXP", "nome": "Fábrica", "tipo": "FABRICA"}
    assert write(client, "/locais", body, key).status_code == 201
    with engine.begin() as db:
        db.execute(
            update(idempotencia)
            .where(idempotencia.c.chave == key)
            .values(expiraEm=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert write(client, "/locais", {**body, "codigo": "FAB-NOVO"}, key).status_code == 201


def test_historico_imutavel_no_banco(client, engine):
    fixture_product(client)
    with pytest.raises(DBAPIError):
        with engine.begin() as db:
            db.execute(text("UPDATE movimentacoes SET observacao='alterada'"))
    with pytest.raises(DBAPIError):
        with engine.begin() as db:
            db.execute(text("DELETE FROM movimentacoes"))


def test_correlacao_quota_e_banco_indisponivel(client, monkeypatch):
    correlation = str(uuid4())
    response = client.get(BASE + "/produtos", headers={"X-Correlation-Id": correlation})
    assert response.headers["X-Correlation-Id"] == correlation
    assert client.get(BASE + "/produtos", headers={"X-Correlation-Id": "bad"}).status_code == 400

    def offline(*args, **kwargs):
        from sqlalchemy.exc import OperationalError

        raise OperationalError("query", {}, RuntimeError("offline"))

    monkeypatch.setattr(Repository, "pagina", offline)
    response = client.get(BASE + "/produtos")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "2"
    assert "offline" not in response.text
