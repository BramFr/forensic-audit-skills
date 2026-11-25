# Infra, DB & Ops Library Policy
- **Gate:** Activate per domain flag (`Infra_Cloud_Azure`, `Database_Postgres`, `Infra_K8s_DevOps`, `Observability_Sentry`).
- **LBYL & Read-Only Default:** Check CLI availability (`az --version`, `psql --version`, `kubectl version --client`, `sentry-cli --version`) before running; default to read-only inspection (`plan`, `diff`, `EXPLAIN`) before mutating infra or schemas.
- **Least Privilege & Secret Hygiene:** Never embed subscription secrets, connection strings, or DSN tokens in skills, docs, or logs.
