#!/bin/sh
set -eu
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=ON_ERROR_STOP=1 --set=runtime_pass="$APP_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE rastreamento_app LOGIN PASSWORD %L', :'runtime_pass') \gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
