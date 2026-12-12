#!/bin/sh
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v migrator_pw="${JODDI_MIGRATOR_PASSWORD:-joddi_migrator_dev_pw}" \
  -v app_pw="${JODDI_APP_PASSWORD:-joddi_app_dev_pw}" <<'EOSQL'
SELECT format('CREATE ROLE joddi_migrator LOGIN PASSWORD %L', :'migrator_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'joddi_migrator')\gexec

SELECT format('CREATE ROLE joddi_app LOGIN PASSWORD %L', :'app_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'joddi_app')\gexec

SELECT 'CREATE DATABASE joddi_dev OWNER joddi_migrator'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'joddi_dev')\gexec

SELECT 'CREATE DATABASE joddi_test OWNER joddi_migrator'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'joddi_test')\gexec

GRANT CONNECT ON DATABASE joddi_dev TO joddi_app;
GRANT CONNECT ON DATABASE joddi_test TO joddi_app;

\connect joddi_dev
GRANT USAGE ON SCHEMA public TO joddi_app;
ALTER DEFAULT PRIVILEGES FOR ROLE joddi_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO joddi_app;
ALTER DEFAULT PRIVILEGES FOR ROLE joddi_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO joddi_app;

\connect joddi_test
GRANT USAGE ON SCHEMA public TO joddi_app;
ALTER DEFAULT PRIVILEGES FOR ROLE joddi_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO joddi_app;
ALTER DEFAULT PRIVILEGES FOR ROLE joddi_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO joddi_app;
EOSQL
