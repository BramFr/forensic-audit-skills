# Supabase & Postgres Engineering Contract

Clean-room contract for Postgres schema modeling, index selection, Row-Level Security (RLS), and safe migrations.

## Schema & Performance Rules
#schema:topic|rule|anti_pattern|check
Data Types|Use `bigint`/`uuid` PKs, `timestamptz`, `numeric` for money|`timestamp` without TZ, `float` for currency, `varchar(N)` guesswork|Inspect DDL column types in migration files
Indexing|Index FK columns, frequent `WHERE`/`ORDER BY` predicates, GIN for JSONB|Unindexed FKs or redundant overlapping B-tree indexes|Verify `EXPLAIN (ANALYZE, BUFFERS)` plan removes seq scans
RLS Security|Enable RLS on every exposed table; wrap `auth.uid()` in `(select auth.uid())`|Public tables without RLS or per-row `auth.uid()` re-evaluation|Check `ENABLE ROW LEVEL SECURITY` and policy `USING`/`WITH CHECK`
Migrations|Idempotent, backward-compatible steps; `CONCURRENTLY` for large indexes|Destructive `DROP COLUMN` or table-locking alters in one deploy|Review migration SQL transaction safety and rollback path
Connection Pool|Use transaction pooler for serverless/short-lived clients|Exhausting direct `max_connections` per request|Verify pool mode and prepared-statement compatibility
