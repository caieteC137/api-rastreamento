"""Jornada J-01 real via HTTP. Cria somente registros fictícios com códigos únicos."""

import json
from datetime import UTC, datetime
from urllib.request import Request, urlopen
from uuid import uuid4


def run(base="http://localhost:8080", identity="http://localhost:8081"):
    with urlopen(identity + "/token?perfil=ADMIN", timeout=5) as response:
        token = json.load(response)["access_token"]

    def call(method, path, body=None):
        headers = {"Authorization": "Bearer " + token}
        if body is not None:
            headers.update({"Content-Type": "application/json", "Idempotency-Key": str(uuid4())})
        request = Request(
            base + "/api/v1" + path,
            method=method,
            headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
        )
        with urlopen(request, timeout=5) as response:
            assert response.headers.get("X-Correlation-Id"), "Correlação ausente"
            return json.load(response)

    suffix = uuid4().hex[:12].upper()
    origin = call(
        "POST",
        "/locais",
        {"codigo": "FAB-" + suffix, "nome": "Fábrica de teste", "tipo": "FABRICA"},
    )
    destination = call(
        "POST",
        "/locais",
        {"codigo": "CD-" + suffix, "nome": "Centro de teste", "tipo": "CENTRO_DISTRIBUICAO"},
    )
    product = call(
        "POST",
        "/produtos",
        {
            "codigoRastreio": "PRD-" + suffix,
            "nome": "Motor de teste",
            "localInicialId": origin["id"],
        },
    )
    path = "/produtos/" + product["id"]
    call("PUT", path + "/destino", {"destinoId": destination["id"], "versaoEsperada": 1})
    call(
        "POST",
        path + "/movimentacoes",
        {"tipo": "SAIDA", "ocorridoEm": datetime.now(UTC).isoformat(), "versaoEsperada": 2},
    )
    transit = call("GET", path + "/rastreamento")["produto"]
    assert transit["status"] == "EM_TRANSITO" and transit["localAtualId"] is None
    call(
        "POST",
        path + "/movimentacoes",
        {"tipo": "CHEGADA", "ocorridoEm": datetime.now(UTC).isoformat(), "versaoEsperada": 3},
    )
    tracking = call("GET", path + "/rastreamento")
    product = tracking["produto"]
    assert product["versao"] == 4 and product["localAtualId"] == destination["id"]
    assert product["proximoDestinoId"] is None and product["status"] == "NO_LOCAL"
    history = call("GET", path + "/movimentacoes")["items"]
    assert [event["tipo"] for event in history] == [
        "CADASTRO",
        "DESTINO_ALTERADO",
        "SAIDA",
        "CHEGADA",
    ]
    print("J-01 passou: cadastro → destino → saída → chegada; 4 eventos, versão 4.")


if __name__ == "__main__":
    run()
