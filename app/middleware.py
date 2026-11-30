import json
import logging
import re
import time
from uuid import UUID, uuid4

from prometheus_client import Counter, Histogram
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from app.auth import RateLimit, subject_hash
from app.domain import BusinessError

logger = logging.getLogger("rastreamento")
REQUESTS = Counter("rastreamento_http_requests_total", "Requisições HTTP", ["operation", "status"])
LATENCY = Histogram("rastreamento_http_duration_seconds", "Duração HTTP", ["operation"])


def error_response(error, correlation):
    headers = {}
    if error.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if error.status in (429, 503):
        headers["Retry-After"] = str(60 - int(time.time()) % 60) if error.status == 429 else "2"
    body = {"code": error.code, "message": error.message, "correlationId": correlation}
    if error.details:
        body["details"] = error.details[:50]
    return JSONResponse(body, status_code=error.status, headers=headers)


def database_error(exc):
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if isinstance(exc, IntegrityError) and state == "23505":
        return BusinessError(409, "CODIGO_DUPLICADO", "Código já cadastrado.")
    if state in ("55P03", "40P01", "40001"):
        return BusinessError(409, "OPERACAO_EM_ANDAMENTO", "Aguarde e tente novamente.")
    return BusinessError(503, "SERVICO_INDISPONIVEL", "Persistência temporariamente indisponível.")


class RequestMiddleware:
    def __init__(self, app, authenticator, contract):
        self.app, self.auth = app, authenticator
        self.rate = RateLimit()
        self.operations = []
        for path, methods in contract["paths"].items():
            pattern = re.compile("^/api/v1" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")
            for method, operation in methods.items():
                self.operations.append((pattern, method.upper(), operation))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start, status, actor, operation = time.monotonic(), 500, None, "outros"
        correlation = str(uuid4())
        headers = Headers(scope=scope)

        async def send_response(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                outgoing = MutableHeaders(scope=message)
                outgoing["X-Correlation-Id"] = correlation
                outgoing["X-Content-Type-Options"] = "nosniff"
                outgoing["Referrer-Policy"] = "no-referrer"
                outgoing["Cache-Control"] = "no-store"
            await send(message)

        try:
            if "x-correlation-id" in headers:
                try:
                    correlation = str(UUID(headers["x-correlation-id"]))
                except ValueError as exc:
                    raise BusinessError(
                        400, "REQUISICAO_INVALIDA", "X-Correlation-Id deve ser UUID."
                    ) from exc
            scope.setdefault("state", {})["correlation_id"] = correlation
            path, method = scope["path"], scope["method"]
            if path == "/api/v1" or path.startswith("/api/v1/") or path == "/metrics":
                matched = next(
                    (
                        op
                        for pattern, verb, op in self.operations
                        if verb == method and pattern.fullmatch(path)
                    ),
                    None,
                )
                operation = matched["operationId"] if matched else "desconhecida"
                try:
                    actor = await run_in_threadpool(self.auth.verify, headers.get("authorization"))
                except BusinessError as exc:
                    if exc.status == 401:
                        client = scope.get("client")
                        self.rate.check(("ip", client[0] if client else "local"), 30)
                    raise
                self.rate.check(("sub", actor.sub), 120)
                required = matched.get("x-required-permissions", []) if matched else []
                if path == "/metrics":
                    required = ["rastreamento:ler"]
                if not set(required).issubset(actor.permissions):
                    raise BusinessError(
                        403, "ACESSO_NEGADO", "Permissão insuficiente para esta operação."
                    )
                scope["state"]["actor"] = actor
                if method in ("POST", "PUT", "PATCH"):
                    if (
                        headers.get("content-type", "").split(";", 1)[0].strip().lower()
                        != "application/json"
                    ):
                        raise BusinessError(415, "TIPO_NAO_SUPORTADO", "Use application/json.")
                    body = bytearray()
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        body.extend(message.get("body", b""))
                        if len(body) > 16 * 1024:
                            raise BusinessError(413, "PAYLOAD_EXCEDIDO", "Corpo excede 16 KiB.")
                        if not message.get("more_body", False):
                            break
                    original_receive = receive
                    consumed = False

                    def reject_constant(value):
                        raise ValueError("JSON não permite NaN ou Infinity.")

                    try:
                        scope["state"]["raw_json"] = json.loads(
                            body.decode("utf-8"), parse_constant=reject_constant
                        )
                    except (ValueError, UnicodeDecodeError) as exc:
                        raise BusinessError(
                            400, "REQUISICAO_INVALIDA", "Informe JSON válido."
                        ) from exc

                    async def replay_body():
                        nonlocal consumed
                        if not consumed:
                            consumed = True
                            return {"type": "http.request", "body": bytes(body), "more_body": False}
                        return await original_receive()

                    receive = replay_body
            await self.app(scope, receive, send_response)
        except BusinessError as exc:
            await error_response(exc, correlation)(scope, receive, send_response)
        except SQLAlchemyError as exc:
            await error_response(database_error(exc), correlation)(scope, receive, send_response)
        except Exception as exc:
            logger.error(
                json.dumps(
                    {
                        "severity": "ERROR",
                        "correlationId": correlation,
                        "errorType": type(exc).__name__,
                    }
                )
            )
            await error_response(
                BusinessError(500, "ERRO_INTERNO", "Falha inesperada."), correlation
            )(scope, receive, send_response)
        finally:
            duration = time.monotonic() - start
            REQUESTS.labels(operation, str(status)).inc()
            LATENCY.labels(operation).observe(duration)
            logger.info(
                json.dumps(
                    {
                        "timestamp": time.time(),
                        "severity": "INFO",
                        "correlationId": correlation,
                        "operation": operation,
                        "status": status,
                        "durationMs": round(duration * 1000, 2),
                        "subject": subject_hash(actor),
                    }
                )
            )
