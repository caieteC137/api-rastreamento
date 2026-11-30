from contextlib import contextmanager
from dataclasses import asdict
from math import ceil
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    create_engine,
    delete,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url

from app.domain import BusinessError, Produto

metadata = MetaData()
locais = Table(
    "locais",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("codigo", String(40), nullable=False, unique=True),
    Column("nome", String(120), nullable=False),
    Column("tipo", String(30), nullable=False),
    Column("criadoEm", DateTime(timezone=True), nullable=False),
    CheckConstraint("tipo IN ('FABRICA','ARMAZEM','CENTRO_DISTRIBUICAO','CLIENTE')"),
    CheckConstraint("codigo ~ '^[A-Z0-9_-]+$' AND length(trim(nome)) > 0"),
)
produtos = Table(
    "produtos",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("codigoRastreio", String(64), nullable=False, unique=True),
    Column("nome", String(120), nullable=False),
    Column("lote", String(60)),
    Column("status", String(20), nullable=False),
    Column("localAtualId", Uuid, ForeignKey("locais.id")),
    Column("ultimoLocalConfirmadoId", Uuid, ForeignKey("locais.id"), nullable=False),
    Column("proximoDestinoId", Uuid, ForeignKey("locais.id")),
    Column("versao", BigInteger, nullable=False),
    Column("criadoEm", DateTime(timezone=True), nullable=False),
    Column("atualizadoEm", DateTime(timezone=True), nullable=False),
    CheckConstraint('"versao" >= 1'),
    CheckConstraint("\"codigoRastreio\" ~ '^[A-Z0-9_-]+$' AND length(trim(nome)) > 0"),
    CheckConstraint(
        "(status = 'NO_LOCAL' AND \"localAtualId\" IS NOT NULL "
        'AND "localAtualId" = "ultimoLocalConfirmadoId") OR '
        "(status = 'EM_TRANSITO' AND \"localAtualId\" IS NULL "
        'AND "proximoDestinoId" IS NOT NULL)'
    ),
    CheckConstraint(
        '"proximoDestinoId" IS NULL OR "proximoDestinoId" <> "ultimoLocalConfirmadoId"'
    ),
)
eventos = Table(
    "movimentacoes",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("produtoId", Uuid, ForeignKey("produtos.id"), nullable=False),
    Column("sequencia", BigInteger, nullable=False),
    Column("tipo", String(30), nullable=False),
    Column("origemId", Uuid, ForeignKey("locais.id")),
    Column("destinoId", Uuid, ForeignKey("locais.id")),
    Column("destinoAnteriorId", Uuid, ForeignKey("locais.id")),
    Column("ocorridoEm", DateTime(timezone=True), nullable=False),
    Column("registradoEm", DateTime(timezone=True), nullable=False),
    Column("responsavelId", String(200), nullable=False),
    Column("observacao", String(500)),
    UniqueConstraint("produtoId", "sequencia"),
    CheckConstraint("tipo IN ('CADASTRO','DESTINO_ALTERADO','SAIDA','CHEGADA')"),
    CheckConstraint('sequencia >= 1 AND "ocorridoEm" <= "registradoEm"'),
)
idempotencia = Table(
    "idempotencia",
    metadata,
    Column("sujeito", String(200), primary_key=True),
    Column("metodo", String(10), primary_key=True),
    Column("caminho", String(300), primary_key=True),
    Column("chave", Uuid, primary_key=True),
    Column("hashCorpo", String(64), nullable=False),
    Column("statusHttp", Integer, nullable=False),
    Column("resposta", JSONB, nullable=False),
    Column("location", String(400)),
    Column("confirmadoEm", DateTime(timezone=True), nullable=False),
    Column("expiraEm", DateTime(timezone=True), nullable=False, index=True),
)
Index("ix_produtos_criado_id", produtos.c.criadoEm, produtos.c.id)
for campo in ("lote", "status", "localAtualId"):
    Index(f"ix_produtos_{campo}", produtos.c[campo], produtos.c.criadoEm, produtos.c.id)
Index("ix_eventos_produto_tempo", eventos.c.produtoId, eventos.c.ocorridoEm)
Index("ix_eventos_produto_tipo_sequencia", eventos.c.produtoId, eventos.c.tipo, eventos.c.sequencia)


def criar_engine(url):
    options = make_url(url).query.get("options", "")
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=2,
        connect_args={
            "connect_timeout": 2,
            "options": options + " -c statement_timeout=2000 "
            "-c lock_timeout=1000 -c idle_in_transaction_session_timeout=3000",
        },
    )


def verificar_banco(engine):
    with engine.connect() as connection:
        connection.execute(text("SELECT 1 FROM locais LIMIT 1"))


class Repository:
    def __init__(self, connection):
        self.db = connection

    def local(self, local_id):
        row = self.db.execute(select(locais).where(locais.c.id == local_id)).mappings().first()
        if row is None:
            raise BusinessError(404, "RECURSO_NAO_ENCONTRADO", "Local não encontrado.")
        return dict(row)

    def produto(self, produto_id, *, bloquear=False):
        query = select(produtos).where(produtos.c.id == produto_id)
        if bloquear:
            query = query.with_for_update()
        row = self.db.execute(query).mappings().first()
        if row is None:
            raise BusinessError(404, "RECURSO_NAO_ENCONTRADO", "Produto não encontrado.")
        return Produto(**row)

    def criar_local(self, dados, instante):
        local = {"id": uuid4(), **dados, "criadoEm": instante}
        self.db.execute(insert(locais).values(**local))
        return local

    def criar_produto(self, produto):
        self.db.execute(insert(produtos).values(**asdict(produto)))

    def salvar_produto(self, produto):
        self.db.execute(
            update(produtos).where(produtos.c.id == produto.id).values(**asdict(produto))
        )

    def acrescentar_evento(self, evento):
        self.db.execute(insert(eventos).values(**asdict(evento)))

    def ultimo_evento(self, produto_id, *, fisico=False):
        query = select(eventos).where(eventos.c.produtoId == produto_id)
        if fisico:
            query = query.where(eventos.c.tipo.in_(["CADASTRO", "SAIDA", "CHEGADA"]))
        return dict(
            self.db.execute(query.order_by(eventos.c.sequencia.desc()).limit(1)).mappings().one()
        )

    def evento(self, produto_id, evento_id):
        row = (
            self.db.execute(
                select(eventos).where(eventos.c.produtoId == produto_id, eventos.c.id == evento_id)
            )
            .mappings()
            .first()
        )
        if row is None:
            raise BusinessError(404, "RECURSO_NAO_ENCONTRADO", "Movimentação não encontrada.")
        return dict(row)

    def pagina(self, recurso, filtros, produto_id=None):
        tabela = {"locais": locais, "produtos": produtos, "eventos": eventos}[recurso]
        condicoes = []
        if produto_id is not None:
            self.produto(produto_id)
            condicoes.append(eventos.c.produtoId == produto_id)
        for campo, valor in filtros.model_dump(exclude_none=True).items():
            if campo in ("page", "pageSize"):
                continue
            if campo == "de":
                condicoes.append(eventos.c.ocorridoEm >= valor)
            elif campo == "ate":
                condicoes.append(eventos.c.ocorridoEm <= valor)
            else:
                condicoes.append(tabela.c[campo] == valor)
        ordem = {
            "locais": [locais.c.codigo, locais.c.id],
            "produtos": [produtos.c.criadoEm, produtos.c.id],
            "eventos": [eventos.c.sequencia],
        }[recurso]
        total = self.db.scalar(select(func.count()).select_from(tabela).where(*condicoes))
        items = self.db.execute(
            select(tabela)
            .where(*condicoes)
            .order_by(*ordem)
            .offset((filtros.page - 1) * filtros.pageSize)
            .limit(filtros.pageSize)
        ).mappings()
        return {
            "items": [dict(row) for row in items],
            "page": filtros.page,
            "pageSize": filtros.pageSize,
            "totalItems": total,
            "totalPages": ceil(total / filtros.pageSize),
        }

    def reservar_chave(self, sujeito, metodo, caminho, chave, hash_corpo, instante, lock_id):
        acquired = self.db.scalar(select(func.pg_try_advisory_xact_lock(lock_id)))
        if not acquired:
            raise BusinessError(
                409, "OPERACAO_EM_ANDAMENTO", "Aguarde e repita a mesma chave e corpo."
            )
        condicao = (
            idempotencia.c.sujeito == sujeito,
            idempotencia.c.metodo == metodo,
            idempotencia.c.caminho == caminho,
            idempotencia.c.chave == chave,
        )
        row = self.db.execute(select(idempotencia).where(*condicao)).mappings().first()
        if row and row["expiraEm"] > instante:
            if row["hashCorpo"] != hash_corpo:
                raise BusinessError(
                    409, "CHAVE_REUTILIZADA", "Use uma nova chave para uma nova intenção."
                )
            return row
        if row:
            self.db.execute(delete(idempotencia).where(*condicao))
        return None

    def salvar_resposta(self, **dados):
        self.db.execute(insert(idempotencia).values(**dados))


@contextmanager
def leitura(engine):
    # Contagem, itens e rastreamento devem enxergar o mesmo snapshot confirmado.
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            connection.execute(text("SET TRANSACTION READ ONLY"))
            yield Repository(connection)
