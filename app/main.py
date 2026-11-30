import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException

from app.auth import Authenticator
from app.config import Settings
from app.domain import BusinessError
from app.middleware import RequestMiddleware, error_response
from app.repository import criar_engine
from app.schemas import (
    CriarLocal,
    CriarProduto,
    DefinirDestino,
    FiltroEventos,
    FiltroLocais,
    FiltroProdutos,
    RegistrarMovimentacao,
)
from app.service import Service

ROOT = Path(__file__).parent
CONTRACT = json.loads((ROOT / "openapi.json").read_text())
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def create_app(settings=None, engine=None, authenticator=None):
    settings = settings or Settings.from_env()
    engine = engine or criar_engine(settings.database_url)
    service = Service(engine)

    @asynccontextmanager
    async def lifespan(application):
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        yield
        engine.dispose()

    api = FastAPI(
        title=CONTRACT["info"]["title"],
        version="1.0.0",
        lifespan=lifespan,
        redirect_slashes=False,
        redoc_url=None,
    )
    api.openapi = lambda: CONTRACT
    api.state.service, api.state.engine = service, engine
    api.add_middleware(
        RequestMiddleware, authenticator=authenticator or Authenticator(settings), contract=CONTRACT
    )
    api.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @api.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        details = [
            {
                "campo": ".".join(map(str, e["loc"]))[:120],
                "motivo": "Valor inválido ou campo não permitido.",
            }
            for e in exc.errors()[:50]
        ]
        return error_response(
            BusinessError(400, "REQUISICAO_INVALIDA", "Revise os campos indicados.", details),
            request.state.correlation_id,
        )

    @api.exception_handler(HTTPException)
    async def http_error(request, exc):
        code = "RECURSO_NAO_ENCONTRADO" if exc.status_code == 404 else "METODO_NAO_SUPORTADO"
        message = "Recurso não encontrado." if exc.status_code == 404 else "Método não suportado."
        response = error_response(
            BusinessError(exc.status_code, code, message), request.state.correlation_id
        )
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @api.get("/", include_in_schema=False)
    def console():
        return FileResponse(ROOT / "static" / "index.html")

    @api.get("/config", include_in_schema=False)
    def config():
        return {
            "demoTokenUrl": settings.demo_token_url
            if settings.environment == "development"
            else None
        }

    @api.get("/health/live", include_in_schema=False)
    def live():
        return {"status": "ok"}

    @api.get("/health/ready", include_in_schema=False)
    def ready():
        service.pronto()
        return {"status": "ready"}

    @api.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    def write(request, operation, data, key, produto_id=None):
        status, body, location = service.escrever(
            operation,
            data,
            request.state.actor.sub,
            request.method,
            request.url.path,
            key,
            request.state.raw_json,
            produto_id,
        )
        return JSONResponse(
            body, status_code=status, headers={"Location": location} if location else {}
        )

    @api.post("/api/v1/locais", status_code=201, operation_id="criarLocal")
    def criar_local(request: Request, dados: CriarLocal, chave: Key):
        return write(request, "local", dados, chave)

    @api.get("/api/v1/locais", operation_id="listarLocais")
    def listar_locais(filtros: Annotated[FiltroLocais, Query()]):
        return service.listar("locais", filtros)

    @api.get("/api/v1/locais/{localId}", operation_id="consultarLocal")
    def consultar_local(localId: UUID):
        return service.consultar("local", localId)

    @api.post("/api/v1/produtos", status_code=201, operation_id="criarProduto")
    def criar_produto(request: Request, dados: CriarProduto, chave: Key):
        return write(request, "produto", dados, chave)

    @api.get("/api/v1/produtos", operation_id="listarProdutos")
    def listar_produtos(filtros: Annotated[FiltroProdutos, Query()]):
        return service.listar("produtos", filtros)

    @api.get("/api/v1/produtos/{produtoId}", operation_id="consultarProduto")
    def consultar_produto(produtoId: UUID):
        return service.consultar("produto", produtoId)

    @api.put("/api/v1/produtos/{produtoId}/destino", operation_id="definirDestino")
    def destino(request: Request, produtoId: UUID, dados: DefinirDestino, chave: Key):
        return write(request, "destino", dados, chave, produtoId)

    @api.post(
        "/api/v1/produtos/{produtoId}/movimentacoes",
        status_code=201,
        operation_id="registrarMovimentacao",
    )
    def movimento(request: Request, produtoId: UUID, dados: RegistrarMovimentacao, chave: Key):
        return write(request, "movimento", dados, chave, produtoId)

    @api.get("/api/v1/produtos/{produtoId}/movimentacoes", operation_id="listarMovimentacoes")
    def historico(produtoId: UUID, filtros: Annotated[FiltroEventos, Query()]):
        return service.listar("eventos", filtros, produtoId)

    @api.get(
        "/api/v1/produtos/{produtoId}/movimentacoes/{movimentacaoId}",
        operation_id="consultarMovimentacao",
    )
    def evento(produtoId: UUID, movimentacaoId: UUID):
        return service.consultar("evento", movimentacaoId, produtoId)

    @api.get("/api/v1/produtos/{produtoId}/rastreamento", operation_id="consultarRastreamento")
    def rastreamento(produtoId: UUID):
        return service.consultar("rastreamento", produtoId)

    return api
