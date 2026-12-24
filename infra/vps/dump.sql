-- Dump and row counts of one moment: both read the same exported snapshot, so they agree on a running system (0046).
-- Run by backup.sh, followed by counts.sql. The dump goes to stdout, the counts to stderr.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT pg_export_snapshot() AS snap \gset
\setenv SNAP :snap
\! pg_dump -U postgres -Fc --snapshot="$SNAP" vajra
\if :SHELL_ERROR
  \warn 'pg_dump failed'
  SELECT pg_dump_failed;
\endif
\o /dev/stderr
