"""RF-001 a RF-012: projeção, histórico e idempotência transacionais."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    for statement in (
        """
        CREATE TABLE locais (
                id uuid PRIMARY KEY,
                codigo varchar(40) NOT NULL UNIQUE CHECK (codigo ~ '^[A-Z0-9_-]+$'),
                nome varchar(120) NOT NULL CHECK (length(trim(nome)) > 0),
                tipo varchar(30) NOT NULL CHECK (tipo IN ('FABRICA','ARMAZEM','CENTRO_DISTRIBUICAO','CLIENTE')),
                "criadoEm" timestamptz NOT NULL
            )
        """,
        """
        CREATE TABLE produtos (
                id uuid PRIMARY KEY,
                "codigoRastreio" varchar(64) NOT NULL UNIQUE CHECK ("codigoRastreio" ~ '^[A-Z0-9_-]+$'),
                nome varchar(120) NOT NULL CHECK (length(trim(nome)) > 0),
                lote varchar(60),
                status varchar(20) NOT NULL,
                "localAtualId" uuid REFERENCES locais(id),
                "ultimoLocalConfirmadoId" uuid NOT NULL REFERENCES locais(id),
                "proximoDestinoId" uuid REFERENCES locais(id),
                versao bigint NOT NULL CHECK (versao >= 1),
                "criadoEm" timestamptz NOT NULL,
                "atualizadoEm" timestamptz NOT NULL,
                CHECK (
                    (status = 'NO_LOCAL' AND "localAtualId" IS NOT NULL AND "localAtualId" = "ultimoLocalConfirmadoId")
                    OR (status = 'EM_TRANSITO' AND "localAtualId" IS NULL AND "proximoDestinoId" IS NOT NULL)
                ),
                CHECK ("proximoDestinoId" IS NULL OR "proximoDestinoId" <> "ultimoLocalConfirmadoId")
            )
        """,
        """
        CREATE TABLE movimentacoes (
                id uuid PRIMARY KEY,
                "produtoId" uuid NOT NULL REFERENCES produtos(id),
                sequencia bigint NOT NULL CHECK (sequencia >= 1),
                tipo varchar(30) NOT NULL CHECK (tipo IN ('CADASTRO','DESTINO_ALTERADO','SAIDA','CHEGADA')),
                "origemId" uuid REFERENCES locais(id),
                "destinoId" uuid REFERENCES locais(id),
                "destinoAnteriorId" uuid REFERENCES locais(id),
                "ocorridoEm" timestamptz NOT NULL,
                "registradoEm" timestamptz NOT NULL,
                "responsavelId" varchar(200) NOT NULL,
                observacao varchar(500),
                UNIQUE ("produtoId",sequencia),
                CHECK ("ocorridoEm" <= "registradoEm")
            )
        """,
        """
        CREATE TABLE idempotencia (
                sujeito varchar(200) NOT NULL,
                metodo varchar(10) NOT NULL,
                caminho varchar(300) NOT NULL,
                chave uuid NOT NULL,
                "hashCorpo" varchar(64) NOT NULL,
                "statusHttp" integer NOT NULL,
                resposta jsonb NOT NULL,
                location varchar(400),
                "confirmadoEm" timestamptz NOT NULL,
                "expiraEm" timestamptz NOT NULL,
                PRIMARY KEY (sujeito,metodo,caminho,chave)
            )
        """,
        """
        CREATE INDEX ix_produtos_criado_id ON produtos("criadoEm",id)
        """,
        """
        CREATE INDEX ix_produtos_lote ON produtos(lote,"criadoEm",id)
        """,
        """
        CREATE INDEX ix_produtos_status ON produtos(status,"criadoEm",id)
        """,
        """
        CREATE INDEX "ix_produtos_localAtualId" ON produtos("localAtualId","criadoEm",id)
        """,
        """
        CREATE INDEX ix_eventos_produto_tempo ON movimentacoes("produtoId","ocorridoEm")
        """,
        """
        CREATE INDEX ix_eventos_produto_tipo_sequencia ON movimentacoes("produtoId",tipo,sequencia)
        """,
        """
        CREATE INDEX "ix_idempotencia_expiraEm" ON idempotencia("expiraEm")
        """,
        """
        CREATE FUNCTION impedir_alteracao_historico() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Histórico imutável' USING ERRCODE = '42501';
            END;
            $$
        """,
        """
        CREATE TRIGGER historico_imutavel BEFORE UPDATE OR DELETE ON movimentacoes
                FOR EACH ROW EXECUTE FUNCTION impedir_alteracao_historico()
        """,
        """
        DO $$ BEGIN
                IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'rastreamento_app') THEN
                    EXECUTE format('GRANT USAGE ON SCHEMA %I TO rastreamento_app', current_schema());
                    GRANT SELECT,INSERT ON locais,movimentacoes TO rastreamento_app;
                    GRANT SELECT,INSERT,UPDATE ON produtos TO rastreamento_app;
                    GRANT SELECT,INSERT,DELETE ON idempotencia TO rastreamento_app;
                END IF;
            END $$;
        """,
    ):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Migração destrutiva exige backup e plano de restauração revisado.")
