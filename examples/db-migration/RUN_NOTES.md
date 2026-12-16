# Database Migration Run Notes

## DBM-2026-04-02-USERS — Concurrent Tenant Index

- Verified `CREATE INDEX CONCURRENTLY` with `lock_timeout = 1500ms` on 50M-row staging clone.
- Query p95 stayed within 1.1% of baseline (`18.6ms` vs `18.4ms`) with `zero_data_loss = true`.
- Verified `direct_api` DBA safety review receipt (`advisory_only = true`).
