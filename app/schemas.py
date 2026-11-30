from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    model_validator,
)

TipoLocal = Literal["FABRICA", "ARMAZEM", "CENTRO_DISTRIBUICAO", "CLIENTE"]
TipoEvento = Literal["CADASTRO", "DESTINO_ALTERADO", "SAIDA", "CHEGADA"]
Nome = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]
Lote = Annotated[str, Field(min_length=1, max_length=60, pattern=r"\S")]
CodigoLocal = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9_-]+$")]
CodigoProduto = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Z0-9_-]+$")]
Versao = Annotated[StrictInt, Field(ge=1)]


def iso_datetime(value):
    if not isinstance(value, str) or "T" not in value.upper():
        raise ValueError("Use uma string ISO 8601 com horário e fuso.")
    return value


Instante = Annotated[AwareDatetime, BeforeValidator(iso_datetime)]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CriarLocal(Entrada):
    codigo: CodigoLocal
    nome: Nome
    tipo: TipoLocal


class CriarProduto(Entrada):
    codigoRastreio: CodigoProduto
    nome: Nome
    localInicialId: UUID
    lote: Lote = None


class DefinirDestino(Entrada):
    destinoId: UUID | None
    versaoEsperada: Versao


class RegistrarMovimentacao(Entrada):
    tipo: Literal["SAIDA", "CHEGADA"]
    ocorridoEm: Instante
    versaoEsperada: Versao
    observacao: Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")] = None


class Paginacao(Entrada):
    page: int = Field(1, ge=1)
    pageSize: int = Field(20, ge=1, le=100)


class FiltroLocais(Paginacao):
    codigo: CodigoLocal | None = None
    tipo: TipoLocal | None = None


class FiltroProdutos(Paginacao):
    codigoRastreio: CodigoProduto | None = None
    lote: Lote | None = None
    status: Literal["NO_LOCAL", "EM_TRANSITO"] | None = None
    localAtualId: UUID | None = None


class FiltroEventos(Paginacao):
    tipo: TipoEvento | None = None
    de: Instante | None = None
    ate: Instante | None = None

    @model_validator(mode="after")
    def intervalo(self):
        if self.de and self.ate and self.de > self.ate:
            raise ValueError("de não pode superar ate.")
        return self
