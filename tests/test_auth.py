import json
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth import Authenticator, RateLimit
from app.domain import BusinessError


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.auth = Authenticator(
            SimpleNamespace(
                jwt_issuer="https://id.test", jwt_audience="api", jwks_url="https://id.test/jwks"
            )
        )
        self.auth.keys = {"test": self.key.public_key()}
        self.auth.expires = float("inf")

    def token(self, **overrides):
        instant = datetime.now(UTC)
        claims = {
            "sub": "operador",
            "iss": "https://id.test",
            "aud": "api",
            "exp": instant + timedelta(minutes=5),
            "nbf": instant,
            "permissions": ["rastreamento:ler"],
        }
        claims.update(overrides)
        return "Bearer " + jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "test"})

    def test_token_valido_e_permissoes(self):
        actor = self.auth.verify(self.token())
        self.assertEqual(actor.sub, "operador")
        self.assertEqual(actor.permissions, frozenset(["rastreamento:ler"]))
        self.assertNotIn("locais:escrever", actor.permissions)

    def test_token_expirado_audience_emissor_inicio_claims(self):
        for overrides in [
            {"exp": 1},
            {"aud": "outra"},
            {"iss": "outro"},
            {"nbf": datetime.now(UTC) + timedelta(hours=1)},
            {"sub": ""},
            {"permissions": "locais:escrever"},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(BusinessError) as caught:
                self.auth.verify(self.token(**overrides))
            self.assertEqual(caught.exception.status, 401)
        for token in [None, "Basic abc", "Bearer lixo", "Bearer " + "a" * 8193]:
            with self.assertRaises(BusinessError) as caught:
                self.auth.verify(token)
            self.assertEqual(caught.exception.status, 401)

    def test_assinatura_e_algoritmo_adulterados(self):
        token = self.token()
        parts = token.split(".")
        parts[2] = ("a" if parts[2][0] != "a" else "b") + parts[2][1:]
        wrong_algorithm = "Bearer " + jwt.encode(
            {"sub": "admin"}, "x" * 32, algorithm="HS256", headers={"kid": "test"}
        )
        for value in [".".join(parts), wrong_algorithm]:
            with self.assertRaises(BusinessError) as caught:
                self.auth.verify(value)
            self.assertEqual(caught.exception.status, 401)

    def test_jwks_cache_falha_fechada_e_rotacao(self):
        import httpx

        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        jwk.update(kid="new", use="sig", alg="RS256")
        response = httpx.Response(
            200, json={"keys": [jwk]}, request=httpx.Request("GET", "https://id.test")
        )
        with patch("app.auth.httpx.Client") as client:
            client.return_value.__enter__.return_value.get.return_value = response
            self.auth.get_key("new")
            self.assertEqual(client.return_value.__enter__.return_value.get.call_count, 1)
            self.auth.get_key("new")
            with self.assertRaises(jwt.InvalidTokenError):
                self.auth.get_key("unknown")
            self.assertEqual(client.return_value.__enter__.return_value.get.call_count, 1)
            self.auth.expires = 0
            self.auth.last_fetch = float("-inf")
            client.return_value.__enter__.return_value.get.side_effect = httpx.ConnectError(
                "offline"
            )
            with self.assertRaises(BusinessError) as caught:
                self.auth.get_key("new")
            self.assertEqual(caught.exception.status, 503)

    def test_quota_janela_fixa_por_sujeito(self):
        limiter = RateLimit()
        with patch("app.auth.time.time", return_value=60):
            for _ in range(120):
                limiter.check("a", 120)
            with self.assertRaises(BusinessError) as caught:
                limiter.check("a", 120)
            self.assertEqual(caught.exception.status, 429)
            limiter.check("b", 120)
        with patch("app.auth.time.time", return_value=120):
            limiter.check("a", 120)


if __name__ == "__main__":
    unittest.main()
