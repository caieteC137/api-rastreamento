from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4


class BusinessError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Produto:
    id: UUID
    codigoRastreio: str
    nome: str
    lote: str | None
    status: str
    localAtualId: UUID | None
    ultimoLocalConfirmadoId: UUID
    proximoDestinoId: UUID | None
    versao: int
    criadoEm: datetime
    atualizadoEm: datetime


@dataclass(frozen=True)
class Movimentacao:
    id: UUID
    produtoId: UUID
    sequencia: int
    tipo: str
    origemId: UUID | None
    destinoId: UUID | None
    destinoAnteriorId: UUID | None
    ocorridoEm: datetime
    registradoEm: datetime
    responsavelId: str
    observacao: str | None


def conferir_versao(produto: Produto, esperada: int):
    if produto.versao != esperada:
        raise BusinessError(
            409, "VERSAO_CONFLITANTE", "O produto foi alterado. Consulte a versão atual."
        )


def cadastrar_produto(codigo, nome, lote, local, sujeito, instante):
    produto = Produto(
        uuid4(), codigo, nome, lote, "NO_LOCAL", local, local, None, 1, instante, instante
    )
    evento = Movimentacao(
        uuid4(), produto.id, 1, "CADASTRO", None, local, None, instante, instante, sujeito, None
    )
    return produto, evento


def definir_destino(produto, destino, esperada, sujeito, instante):
    conferir_versao(produto, esperada)
    if produto.status != "NO_LOCAL":
        raise BusinessError(409, "ESTADO_INVALIDO", "Não é permitido planejar durante o trânsito.")
    if destino == produto.localAtualId:
        raise BusinessError(422, "DESTINO_INVALIDO", "O destino deve ser diferente do local atual.")
    if destino == produto.proximoDestinoId:
        return produto, None
    atualizado = replace(
        produto, proximoDestinoId=destino, versao=produto.versao + 1, atualizadoEm=instante
    )
    evento = Movimentacao(
        uuid4(),
        produto.id,
        atualizado.versao,
        "DESTINO_ALTERADO",
        produto.localAtualId,
        destino,
        produto.proximoDestinoId,
        instante,
        instante,
        sujeito,
        None,
    )
    return atualizado, evento


def movimentar(produto, tipo, ocorrido, esperada, sujeito, observacao, ultimo_fisico, instante):
    conferir_versao(produto, esperada)
    if tipo not in ("SAIDA", "CHEGADA"):
        raise BusinessError(400, "REQUISICAO_INVALIDA", "Informe SAIDA ou CHEGADA.")
    if (tipo == "SAIDA" and (produto.status != "NO_LOCAL" or not produto.proximoDestinoId)) or (
        tipo == "CHEGADA" and produto.status != "EM_TRANSITO"
    ):
        raise BusinessError(409, "ESTADO_INVALIDO", "Operação incompatível com o estado atual.")
    if ocorrido.tzinfo is None or ocorrido.utcoffset() is None:
        raise BusinessError(400, "REQUISICAO_INVALIDA", "O horário deve conter fuso.")
    ocorrido = ocorrido.astimezone(UTC)
    if ocorrido > instante or ocorrido < ultimo_fisico:
        raise BusinessError(
            422, "DATA_MOVIMENTACAO_INVALIDA", "Revise o horário e o último evento físico."
        )
    destino = produto.proximoDestinoId
    atualizado = replace(
        produto,
        status="EM_TRANSITO" if tipo == "SAIDA" else "NO_LOCAL",
        localAtualId=None if tipo == "SAIDA" else destino,
        ultimoLocalConfirmadoId=produto.ultimoLocalConfirmadoId if tipo == "SAIDA" else destino,
        proximoDestinoId=destino if tipo == "SAIDA" else None,
        versao=produto.versao + 1,
        atualizadoEm=instante,
    )
    evento = Movimentacao(
        uuid4(),
        produto.id,
        atualizado.versao,
        tipo,
        produto.ultimoLocalConfirmadoId,
        destino,
        destino,
        ocorrido,
        instante,
        sujeito,
        observacao,
    )
    return atualizado, evento
