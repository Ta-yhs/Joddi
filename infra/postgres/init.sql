-- =============================================================================
-- Joddi Lite — PostgreSQL Least-Privilege Bootstrap Script
-- =============================================================================
-- Creates:
--   1. `joddi_migrator` role: owns schema objects, runs Alembic migrations.
--   2. `joddi_app` role: restricted runtime role (immutable tables will revoke
--      UPDATE/DELETE and enforce triggers via Alembic migrations per FR-LED-002).
--   3. Databases: `joddi_dev` and `joddi_test`.
--
-- Usage on local PostgreSQL:
--   sudo -u postgres psql -f infra/postgres/init.sql
--
-- Also mounted automatically into /docker-entrypoint-initdb.d/ in Docker Compose.
-- =============================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'joddi_migrator') THEN
        CREATE ROLE joddi_migrator LOGIN PASSWORD 'joddi_migrator_dev_pw';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'joddi_app') THEN
        CREATE ROLE joddi_app LOGIN PASSWORD 'joddi_app_dev_pw';
    END IF;
END
$$;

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
