"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-05-23 00:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("source", sa.String(64), nullable=False, index=True),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("source_document_hash", sa.String(64), nullable=False, index=True),
        sa.Column("fetch_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_content", sa.Text, nullable=False),
        sa.Column("entity_ids_json", sa.Text, nullable=False, server_default="[]"),
        sa.Column("event_type", sa.String(64), nullable=False, index=True),
        sa.Column("metadata_json", sa.Text, nullable=False, server_default="{}"),
    )

    op.create_table(
        "triage_results",
        sa.Column("event_id", sa.String(64), sa.ForeignKey("events.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("is_significant", sa.Boolean, nullable=False),
        sa.Column("significance_score", sa.Float, nullable=False),
        sa.Column("triage_model", sa.String(64), nullable=False),
        sa.Column("triage_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reasoning", sa.Text, nullable=False),
        sa.Column("suggested_enrichment", sa.String(16), nullable=False),
    )

    op.create_table(
        "enrichments",
        sa.Column("event_id", sa.String(64), sa.ForeignKey("events.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("enrichment_model", sa.String(64), nullable=False),
        sa.Column("enrichment_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enrichment_cost_usd", sa.Float, nullable=False, server_default="0"),
        sa.Column("ensemble_runs", sa.Integer, nullable=False),
        sa.Column("ensemble_agreement", sa.Float, nullable=False),
        sa.Column("document_map_json", sa.Text, nullable=True),
        sa.Column("hostile_review_json", sa.Text, nullable=True),
        sa.Column("triangulation_results_json", sa.Text, nullable=False, server_default="[]"),
        sa.Column("evidence_trails_json", sa.Text, nullable=False, server_default="[]"),
        sa.Column("confidence_json", sa.Text, nullable=False),
    )

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("event_id", sa.String(64), sa.ForeignKey("events.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("sent_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivery_status", sa.String(16), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
    )

    op.create_table(
        "monitor_cursors",
        sa.Column("source", sa.String(64), primary_key=True),
        sa.Column("entity_id", sa.String(64), primary_key=True),
        sa.Column("event_type", sa.String(64), primary_key=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("monitor_cursors")
    op.drop_table("alerts")
    op.drop_table("enrichments")
    op.drop_table("triage_results")
    op.drop_table("events")
