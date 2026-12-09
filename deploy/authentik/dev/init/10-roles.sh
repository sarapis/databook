#!/bin/sh
# Mirrors what the prod setup will create on the existing Postgres 17: one role
# and one database each for Authentik and for accounts (plan decision 15), plus
# a stand-in databook_api so the migration's read-only GRANT is exercised.
set -eu
psql -v ON_ERROR_STOP=1 -U postgres <<SQL
CREATE ROLE authentik LOGIN PASSWORD '${AUTHENTIK_DB_PASS}';
CREATE DATABASE authentik OWNER authentik;
CREATE ROLE databook_accounts LOGIN PASSWORD '${ACCOUNTS_DB_PASS}';
CREATE DATABASE accounts OWNER databook_accounts;
REVOKE ALL ON DATABASE accounts FROM PUBLIC;
CREATE ROLE databook_api LOGIN PASSWORD '${ACCOUNTS_DB_PASS}';
GRANT CONNECT ON DATABASE accounts TO databook_api;
-- The harness api's (empty) data database, with the one service user whose
-- JWT the app sends as FAPI_KEY (minted by the api's own login manager).
CREATE DATABASE databook OWNER databook_api;
\c databook
SET ROLE databook_api;
CREATE TABLE users (id integer PRIMARY KEY, email text UNIQUE NOT NULL, pwdhash text NOT NULL, scope text NOT NULL);
INSERT INTO users VALUES (1, 'app-service@databook.test', 'not-a-password-login-disabled', 'full');
SQL
