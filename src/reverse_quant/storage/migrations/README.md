# Migrations

`0001_initial.sql` is the schema. At runtime the application calls
`Base.metadata.create_all(engine)` (in `repository.engine_from_url`) which
issues equivalent DDL — this file is the source of truth for the **production
migration path** (Alembic on top of Postgres).

When promoting from local SQLite to Postgres:

```bash
alembic init alembic
# adapt env.py to import reverse_quant.storage.models.Base
alembic revision --autogenerate -m "0001 initial"
# verify the generated ops match 0001_initial.sql
alembic upgrade head
```

Subsequent schema changes go through Alembic; never edit existing migration
files.
