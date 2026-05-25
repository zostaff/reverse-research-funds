-- Initial schema. SQLAlchemy generates the same DDL at runtime via
-- `Base.metadata.create_all(engine)`; this file is the source of truth for the
-- production migration path (Alembic).
--
-- To convert: `alembic init`, then `alembic revision --autogenerate -m "initial"`
-- and copy the generated ops. We keep raw SQL here because it is the most
-- portable starting point if the production target is Postgres.

CREATE TABLE IF NOT EXISTS events (
  id                    VARCHAR(64) PRIMARY KEY,
  source                VARCHAR(64) NOT NULL,
  source_url            TEXT NOT NULL,
  source_document_hash  VARCHAR(64) NOT NULL,
  fetch_timestamp       TIMESTAMP WITH TIME ZONE NOT NULL,
  raw_content           TEXT NOT NULL,
  entity_ids_json       TEXT NOT NULL DEFAULT '[]',
  event_type            VARCHAR(64) NOT NULL,
  metadata_json         TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_events_source ON events (source);
CREATE INDEX IF NOT EXISTS ix_events_hash   ON events (source_document_hash);
CREATE INDEX IF NOT EXISTS ix_events_type   ON events (event_type);

CREATE TABLE IF NOT EXISTS triage_results (
  event_id              VARCHAR(64) PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  is_significant        BOOLEAN NOT NULL,
  significance_score    DOUBLE PRECISION NOT NULL,
  triage_model          VARCHAR(64) NOT NULL,
  triage_timestamp      TIMESTAMP WITH TIME ZONE NOT NULL,
  reasoning             TEXT NOT NULL,
  suggested_enrichment  VARCHAR(16) NOT NULL
);

CREATE TABLE IF NOT EXISTS enrichments (
  event_id                    VARCHAR(64) PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  enrichment_model            VARCHAR(64) NOT NULL,
  enrichment_timestamp        TIMESTAMP WITH TIME ZONE NOT NULL,
  enrichment_cost_usd         DOUBLE PRECISION NOT NULL DEFAULT 0,
  ensemble_runs               INTEGER NOT NULL,
  ensemble_agreement          DOUBLE PRECISION NOT NULL,
  document_map_json           TEXT,
  hostile_review_json         TEXT,
  triangulation_results_json  TEXT NOT NULL DEFAULT '[]',
  evidence_trails_json        TEXT NOT NULL DEFAULT '[]',
  confidence_json             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
  id              VARCHAR(64) PRIMARY KEY,
  event_id        VARCHAR(64) NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  channel         VARCHAR(32) NOT NULL,
  sent_timestamp  TIMESTAMP WITH TIME ZONE NOT NULL,
  delivery_status VARCHAR(16) NOT NULL,
  payload_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_alerts_event ON alerts (event_id);
