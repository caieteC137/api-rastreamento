"""Gera as duas senhas locais sem sobrescrever configuração existente."""

import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print(".env já existe; configuração preservada.")
else:
    with os.fdopen(fd, "w") as stream:
        stream.write(f"POSTGRES_PASSWORD={secrets.token_hex(24)}\n")
        stream.write(f"APP_DB_PASSWORD={secrets.token_hex(24)}\n")
    print(".env criado. Execute: docker compose up --build -d")
