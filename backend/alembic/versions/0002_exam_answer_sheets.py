"""Add exam_answer_sheets table for student answer sheet records (max 5 per exam)

Revision ID: 0002_exam_answer_sheets
Revises: 0001_initial_schema
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002_exam_answer_sheets"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE exam_answer_sheets (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_id           UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            original_filename VARCHAR(255) NOT NULL,
            content_type      VARCHAR(120) NOT NULL,
            file_size         INTEGER NOT NULL CHECK (file_size > 0),
            file_storage_key  TEXT NOT NULL,
            uploaded_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute("CREATE INDEX idx_exam_answer_sheets_exam ON exam_answer_sheets(exam_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS exam_answer_sheets CASCADE")
