-- One line per table: count|schema.table|rows
\set ON_ERROR_STOP on
SELECT format('SELECT %L, %L, count(*) FROM %I.%I', 'count', schemaname || '.' || tablename, schemaname, tablename)
FROM pg_tables
WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
ORDER BY (schemaname || '.' || tablename) COLLATE "C"
\gexec
