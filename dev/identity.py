"""Provedor de identidade descartável, exclusivamente para a demonstração local."""

import json
import os
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

if os.getenv("APP_ENV") != "development":
    raise RuntimeError("Identidade de demonstração exige APP_ENV=development.")

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
kid = str(uuid4())
public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
public_jwk.update(kid=kid, alg="RS256", use="sig")
app = FastAPI(title="Identidade local de teste")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ["DEMO_ALLOWED_ORIGINS"].split(","),
    allow_methods=["GET"],
    allow_headers=[],
)
PERMISSIONS = {
    "CONSULTA": ["rastreamento:ler"],
    "OPERADOR": ["rastreamento:ler", "produtos:escrever", "movimentacoes:escrever"],
    "ADMIN": ["rastreamento:ler", "produtos:escrever", "movimentacoes:escrever", "locais:escrever"],
}


@app.get("/jwks")
def jwks():
    return {"keys": [public_jwk]}


@app.get("/token")
def token(response: Response, perfil: Literal["ADMIN", "OPERADOR", "CONSULTA"] = "CONSULTA"):
    response.headers["Cache-Control"] = "no-store"
    instante = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": os.environ["JWT_ISSUER"],
            "aud": os.environ["JWT_AUDIENCE"],
            "sub": perfil.lower() + "-demo",
            "iat": instante,
            "nbf": instante,
            "exp": instante + timedelta(minutes=30),
            "permissions": PERMISSIONS[perfil],
        },
        key,
        algorithm="RS256",
        headers={"kid": kid},
    )
    return {"access_token": token, "token_type": "Bearer", "expires_in": 1800}
