-- =============================================================================
-- Finora Lite — PostgreSQL Least-Privilege Bootstrap Script
-- =============================================================================
-- Creates:
--   1. `finora_migrator` role: owns schema objects, runs Alembic migrations.
--   2. `finora_app` role: restricted runtime role (immutable tables will revoke
--      UPDATE/DELETE and enforce triggers via Alembic migrations per FR-LED-002).
--   3. Databases: `finora_dev` and `finora_test`.
--
-- Usage on local PostgreSQL:
--   sudo -u postgres psql -f infra/postgres/init.sql
--
-- Also mounted automatically into /docker-entrypoint-initdb.d/ in Docker Compose.
-- =============================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finora_migrator') THEN
        CREATE ROLE finora_migrator LOGIN PASSWORD 'finora_migrator_dev_pw';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finora_app') THEN
        CREATE ROLE finora_app LOGIN PASSWORD 'finora_app_dev_pw';
    END IF;
END
$$;

SELECT 'CREATE DATABASE finora_dev OWNER finora_migrator'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'finora_dev')\gexec

SELECT 'CREATE DATABASE finora_test OWNER finora_migrator'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'finora_test')\gexec

GRANT CONNECT ON DATABASE finora_dev TO finora_app;
GRANT CONNECT ON DATABASE finora_test TO finora_app;

\connect finora_dev
GRANT USAGE ON SCHEMA public TO finora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE finora_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO finora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE finora_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO finora_app;

\connect finora_test
GRANT USAGE ON SCHEMA public TO finora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE finora_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO finora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE finora_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO finora_app;
