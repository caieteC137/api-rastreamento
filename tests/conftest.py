import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.auth import Actor
from app.config import Settings
from app.domain import BusinessError
from app.main import create_app
from app.repository import criar_engine


class TestIdentity:
    def verify(self, authorization):
        permissions = {
            "consulta": ["rastreamento:ler"],
            "operador": ["rastreamento:ler", "produtos:escrever", "movimentacoes:escrever"],
            "admin": [
                "rastreamento:ler",
                "produtos:escrever",
                "movimentacoes:escrever",
                "locais:escrever",
            ],
        }
        subject = (authorization or "").removeprefix("Bearer ")
        if subject not in permissions:
            raise BusinessError(401, "NAO_AUTENTICADO", "Token de teste inválido.")
        return Actor(subject, frozenset(permissions[subject]))


@pytest.fixture
def engine(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Defina TEST_DATABASE_URL para executar integração com PostgreSQL real.")
    # Schema exclusivo evita apagar dados ou tabelas existentes no banco de testes.
    schema = "test_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    parsed = make_url(url)
    options = parsed.query.get("options", "") + f" -csearch_path={schema}"
    isolated = parsed.update_query_dict({"options": options.strip()}).render_as_string(
        hide_password=False
    )
    monkeypatch.setenv("DATABASE_URL", isolated)
    try:
        command.upgrade(Config("alembic.ini"), "head")
        test_engine = criar_engine(isolated)
        try:
            yield test_engine
        finally:
            test_engine.dispose()
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def client(engine):
    settings = Settings(
        "postgresql+psycopg://unused", "https://id.test", "api", "https://id.test/jwks"
    )
    with TestClient(create_app(settings, engine, TestIdentity())) as client:
        client.headers["Authorization"] = "Bearer admin"
        yield client
