import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError

from app.config import Settings
from app.schemas import (
    CriarLocal,
    CriarProduto,
    DefinirDestino,
    FiltroEventos,
    FiltroProdutos,
    RegistrarMovimentacao,
)


class ValidationTests(unittest.TestCase):
    def test_campos_desconhecidos_nulos_vazios_e_limites(self):
        valid = {"codigoRastreio": "PRD-01", "nome": "Motor", "localInicialId": str(uuid4())}
        for extra in [
            {"lote": None},
            {"nome": " "},
            {"nome": "a" * 121},
            {"codigoRastreio": "pr d"},
            {"responsavelId": "admin"},
            {"lote": " "},
            {"localInicialId": "invalido"},
        ]:
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                CriarProduto.model_validate({**valid, **extra})
        self.assertIsNone(CriarProduto.model_validate(valid).lote)
        for version in [True, "1", 0, -1, 1.5]:
            with self.assertRaises(ValidationError):
                DefinirDestino(destinoId=None, versaoEsperada=version)
        self.assertIsNone(DefinirDestino(destinoId=None, versaoEsperada=1).destinoId)
        with self.assertRaises(ValidationError):
            DefinirDestino(versaoEsperada=1)
        with self.assertRaises(ValidationError):
            CriarLocal(codigo="x", nome="Fábrica", tipo="FABRICA")

    def test_filtros_e_fuso_obrigatorio(self):
        for values in [{"pageSize": 101}, {"page": 0}, {"extra": "x"}, {"status": "ENTREGUE"}]:
            with self.assertRaises(ValidationError):
                FiltroProdutos.model_validate(values)
        for values in [
            {"de": "2026-01-01T00:00:00"},
            {"de": "2026-02-01T00:00:00Z", "ate": "2026-01-01T00:00:00Z"},
        ]:
            with self.assertRaises(ValidationError):
                FiltroEventos.model_validate(values)
        for values in [
            {"ocorridoEm": "2026-01-01T00:00:00"},
            {"ocorridoEm": 1790000000},
            {"ocorridoEm": "1790000000"},
            {"observacao": " "},
            {"tipo": "CADASTRO"},
            {"origemId": str(uuid4())},
        ]:
            with self.assertRaises(ValidationError):
                RegistrarMovimentacao.model_validate(
                    {
                        "tipo": "SAIDA",
                        "ocorridoEm": "2026-01-01T00:00:00Z",
                        "versaoEsperada": 1,
                        **values,
                    }
                )

    def test_configuracao_fechada_fora_de_desenvolvimento(self):
        env = {
            "DATABASE_URL": "postgresql+psycopg://test@localhost/test",
            "JWT_ISSUER": "https://id.test",
            "JWT_AUDIENCE": "api",
            "JWKS_URL": "https://id.test/jwks",
        }
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(Settings.from_env().environment, "production")
            with patch.dict(os.environ, {"JWKS_URL": "http://identity/jwks"}):
                with self.assertRaises(ValueError):
                    Settings.from_env()
            with patch.dict(os.environ, {"DEMO_TOKEN_URL": "http://localhost:8081/token"}):
                with self.assertRaises(ValueError):
                    Settings.from_env()
            with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///file.db"}):
                with self.assertRaises(ValueError):
                    Settings.from_env()


if __name__ == "__main__":
    unittest.main()
