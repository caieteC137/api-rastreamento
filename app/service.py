import hashlib
import json
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app import domain
from app.repository import Repository, leitura, verificar_banco


def json_value(value):
    if is_dataclass(value):
        return json_value(asdict(value))
    if isinstance(value, dict):
        return {key: json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return value


class Service:
    def __init__(self, engine):
        self.engine = engine

    def pronto(self):
        verificar_banco(self.engine)

    def escrever(self, operacao, dados, sujeito, metodo, caminho, chave, corpo, produto_id=None):
        normalized = json.dumps(
            corpo, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        fingerprint = hashlib.sha256(normalized.encode()).hexdigest()
        lock_scope = json.dumps([sujeito, metodo, caminho, str(chave)], separators=(",", ":"))
        lock_id = int.from_bytes(hashlib.sha256(lock_scope.encode()).digest()[:8], signed=True)
        with self.engine.begin() as connection:
            repo = Repository(connection)
            replay = repo.reservar_chave(
                sujeito, metodo, caminho, chave, fingerprint, domain.now(), lock_id
            )
            if replay:
                return replay["statusHttp"], replay["resposta"], replay["location"]
            status, location = 200, None
            if operacao == "local":
                resposta = repo.criar_local(dados.model_dump(), domain.now())
                status, location = 201, f"/api/v1/locais/{resposta['id']}"
            elif operacao == "produto":
                repo.local(dados.localInicialId)
                produto, evento = domain.cadastrar_produto(
                    dados.codigoRastreio,
                    dados.nome,
                    dados.lote,
                    dados.localInicialId,
                    sujeito,
                    domain.now(),
                )
                repo.criar_produto(produto)
                repo.acrescentar_evento(evento)
                resposta = produto
                status, location = 201, f"/api/v1/produtos/{produto.id}"
            else:
                produto = repo.produto(produto_id, bloquear=True)
                domain.conferir_versao(produto, dados.versaoEsperada)
                if operacao == "destino":
                    if dados.destinoId is not None:
                        repo.local(dados.destinoId)
                    atualizado, evento = domain.definir_destino(
                        produto, dados.destinoId, dados.versaoEsperada, sujeito, domain.now()
                    )
                    resposta = atualizado
                else:
                    ultimo = repo.ultimo_evento(produto.id, fisico=True)
                    atualizado, evento = domain.movimentar(
                        produto,
                        dados.tipo,
                        dados.ocorridoEm,
                        dados.versaoEsperada,
                        sujeito,
                        dados.observacao,
                        ultimo["ocorridoEm"],
                        domain.now(),
                    )
                    resposta = evento
                    status = 201
                    location = f"/api/v1/produtos/{produto.id}/movimentacoes/{evento.id}"
                if evento:
                    repo.salvar_produto(atualizado)
                    repo.acrescentar_evento(evento)
            body = json_value(resposta)
            confirmado = domain.now()
            repo.salvar_resposta(
                sujeito=sujeito,
                metodo=metodo,
                caminho=caminho,
                chave=chave,
                hashCorpo=fingerprint,
                statusHttp=status,
                resposta=body,
                location=location,
                confirmadoEm=confirmado,
                expiraEm=confirmado + timedelta(hours=24),
            )
        return status, body, location

    def listar(self, recurso, filtros, produto_id=None):
        with leitura(self.engine) as repo:
            return json_value(repo.pagina(recurso, filtros, produto_id))

    def consultar(self, recurso, recurso_id, produto_id=None):
        with leitura(self.engine) as repo:
            if recurso == "local":
                result = repo.local(recurso_id)
            elif recurso == "produto":
                result = repo.produto(recurso_id)
            elif recurso == "evento":
                result = repo.evento(produto_id, recurso_id)
            else:
                result = {
                    "produto": repo.produto(recurso_id),
                    "ultimaMovimentacao": repo.ultimo_evento(recurso_id),
                    "consultadoEm": domain.now(),
                }
            return json_value(result)
