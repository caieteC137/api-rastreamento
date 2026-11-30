import hashlib
import threading
import time
from dataclasses import dataclass

import httpx
import jwt

from app.domain import BusinessError


@dataclass(frozen=True)
class Actor:
    sub: str
    permissions: frozenset[str]


class Authenticator:
    def __init__(self, settings):
        self.settings = settings
        self.keys = {}
        self.expires = 0
        self.last_fetch = float("-inf")
        self.lock = threading.Lock()

    def verify(self, authorization):
        if not authorization or not authorization.lower().startswith("bearer "):
            raise BusinessError(401, "NAO_AUTENTICADO", "Informe um token Bearer válido.")
        token = authorization[7:].strip()
        if not token or len(token) > 8192:
            raise BusinessError(401, "NAO_AUTENTICADO", "Token inválido ou expirado.")
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str) or not 1 <= len(kid) <= 200:
                raise jwt.InvalidTokenError()
            key = self.get_key(kid)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.settings.jwt_audience,
                issuer=self.settings.jwt_issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
            sub, permissions = claims["sub"], claims.get("permissions", [])
            if not isinstance(sub, str) or not sub.strip() or len(sub) > 200:
                raise jwt.InvalidTokenError()
            if not isinstance(permissions, list) or not all(
                isinstance(p, str) for p in permissions
            ):
                raise jwt.InvalidTokenError()
            return Actor(sub, frozenset(permissions))
        except jwt.InvalidTokenError as exc:
            raise BusinessError(401, "NAO_AUTENTICADO", "Token inválido ou expirado.") from exc

    def get_key(self, kid):
        with self.lock:
            instante = time.monotonic()
            if instante < self.expires and kid in self.keys:
                return self.keys[kid]
            # Limita atualizações forçadas por tokens com kid desconhecido.
            if instante - self.last_fetch >= 5:
                self.last_fetch = instante
                try:
                    with httpx.Client(timeout=2, follow_redirects=False, trust_env=False) as client:
                        response = client.get(self.settings.jwks_url)
                        response.raise_for_status()
                    keys = jwt.PyJWKSet.from_dict(response.json()).keys
                    parsed = {
                        key.key_id: key.key
                        for key in keys
                        if key.key_id
                        and key.algorithm_name == "RS256"
                        and key.public_key_use in (None, "sig")
                    }
                    if not parsed:
                        raise ValueError("JWKS sem chaves de assinatura RS256.")
                    self.keys, self.expires = parsed, instante + 900
                except (httpx.HTTPError, ValueError, jwt.PyJWTError) as exc:
                    if instante >= self.expires:
                        raise BusinessError(
                            503, "SERVICO_INDISPONIVEL", "Identidade indisponível."
                        ) from exc
            if instante >= self.expires:
                raise BusinessError(503, "SERVICO_INDISPONIVEL", "Identidade indisponível.")
            if kid not in self.keys:
                raise jwt.InvalidTokenError()
            return self.keys[kid]


class RateLimit:
    def __init__(self):
        self.window = -1
        self.counters = {}
        self.lock = threading.Lock()

    def check(self, key, limit):
        window = int(time.time()) // 60
        with self.lock:
            if self.window != window:
                self.window, self.counters = window, {}
            count = self.counters.get(key, 0) + 1
            self.counters[key] = count
            if count > limit:
                raise BusinessError(429, "LIMITE_EXCEDIDO", "Limite de consumo excedido.")


def subject_hash(actor):
    return hashlib.sha256(actor.sub.encode()).hexdigest()[:16] if actor else None
