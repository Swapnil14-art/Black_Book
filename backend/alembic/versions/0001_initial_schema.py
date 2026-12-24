"""Initial schema matching PROJECT_SPEC.md

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')

    op.execute("CREATE TYPE user_role AS ENUM ('faculty', 'admin')")
    op.execute(
        "CREATE TYPE exam_status AS ENUM ('processing', 'pending_verification', 'draft', 'completed', 'failed')"
    )
    op.execute(
        "CREATE TYPE job_file_type AS ENUM ('student_list', 'course_policy', 'question_paper')"
    )
    op.execute("CREATE TYPE job_status AS ENUM ('queued', 'running', 'completed', 'failed')")

    op.execute(
        """
        CREATE TABLE users (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            email           VARCHAR(255) NOT NULL UNIQUE,
            password_hash   TEXT NOT NULL,
            full_name       VARCHAR(255) NOT NULL,
            role            user_role NOT NULL DEFAULT 'faculty',
            department      VARCHAR(150),
            is_active       BOOLEAN NOT NULL DEFAULT TRUE,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE subjects (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_user_id       UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            institute_name      VARCHAR(255) NOT NULL,
            school_name         VARCHAR(255),
            programme           VARCHAR(100) NOT NULL,
            branch              VARCHAR(150) NOT NULL,
            academic_year       VARCHAR(20) NOT NULL,
            year_of_study       VARCHAR(50) NOT NULL,
            semester            VARCHAR(50) NOT NULL,
            subject_code        VARCHAR(50),
            subject_name        VARCHAR(255) NOT NULL,
            faculty_name        VARCHAR(255) NOT NULL,
            metadata_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
            policy_file_key     TEXT,
            raw_policy_text     TEXT,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute("CREATE INDEX idx_subjects_owner ON subjects(owner_user_id)")
    op.execute("CREATE INDEX idx_subjects_academic_year ON subjects(academic_year, semester)")

    op.execute(
        """
        CREATE TABLE course_outcomes (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            subject_id      UUID NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            co_number       SMALLINT NOT NULL CHECK (co_number >= 1 AND co_number <= 12),
            co_code         VARCHAR(10) NOT NULL,
            description     TEXT NOT NULL,
            blooms_level    VARCHAR(30),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (subject_id, co_number),
            UNIQUE (subject_id, co_code)
        )
        """
    )
    op.execute("CREATE INDEX idx_course_outcomes_subject ON course_outcomes(subject_id)")

    op.execute(
        """
        CREATE TABLE students (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            subject_id      UUID NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            sr_no           INTEGER NOT NULL CHECK (sr_no >= 1),
            roll_no         VARCHAR(50) NOT NULL,
            sap_no          VARCHAR(50) NOT NULL,
            full_name       VARCHAR(255) NOT NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (subject_id, sap_no),
            UNIQUE (subject_id, sr_no)
        )
        """
    )
    op.execute("CREATE INDEX idx_students_subject_order ON students(subject_id, sr_no)")

    op.execute(
        """
        CREATE TABLE exams (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            subject_id              UUID NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            assessment_name         VARCHAR(150) NOT NULL,
            total_paper_marks       NUMERIC(6, 2) NOT NULL CHECK (total_paper_marks > 0),
            has_optional_questions  BOOLEAN NOT NULL DEFAULT FALSE,
            status                  exam_status NOT NULL DEFAULT 'processing',
            question_paper_key      TEXT,
            raw_extracted_text      TEXT,
            raw_ai_snapshot_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
            last_edited_at          TIMESTAMPTZ,
            verified_at             TIMESTAMPTZ,
            completed_at            TIMESTAMPTZ,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute("CREATE INDEX idx_exams_subject_status ON exams(subject_id, status)")
    op.execute("CREATE INDEX idx_exams_last_edited ON exams(last_edited_at DESC NULLS LAST)")

    op.execute(
        """
        CREATE TABLE exam_questions (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_id             UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            question_label      VARCHAR(30) NOT NULL,
            part_label          VARCHAR(30) NOT NULL DEFAULT '',
            co_number           SMALLINT NOT NULL CHECK (co_number >= 1 AND co_number <= 12),
            max_marks           NUMERIC(6, 2) NOT NULL CHECK (max_marks > 0),
            display_order       INTEGER NOT NULL CHECK (display_order >= 1),
            co_source           VARCHAR(20) NOT NULL DEFAULT 'explicit',
            is_optional_group   VARCHAR(50),
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (exam_id, display_order)
        )
        """
    )
    op.execute("CREATE INDEX idx_exam_questions_exam_order ON exam_questions(exam_id, display_order)")

    op.execute(
        """
        CREATE TABLE student_marks (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_id         UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            student_id      UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            question_id     UUID NOT NULL REFERENCES exam_questions(id) ON DELETE CASCADE,
            marks_obtained  NUMERIC(6, 2) CHECK (marks_obtained IS NULL OR marks_obtained >= 0),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (exam_id, student_id, question_id)
        )
        """
    )
    op.execute("CREATE INDEX idx_student_marks_exam ON student_marks(exam_id)")
    op.execute("CREATE INDEX idx_student_marks_exam_student ON student_marks(exam_id, student_id)")

    op.execute(
        """
        CREATE TABLE processing_jobs (
            job_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            subject_id          UUID REFERENCES subjects(id) ON DELETE CASCADE,
            exam_id             UUID REFERENCES exams(id) ON DELETE CASCADE,
            file_type           job_file_type NOT NULL,
            original_filename   VARCHAR(255) NOT NULL,
            file_storage_key    TEXT NOT NULL,
            status              job_status NOT NULL DEFAULT 'queued',
            extraction_method   VARCHAR(100),
            pages_total         INTEGER,
            pages_ocr_fallback  INTEGER DEFAULT 0,
            error_message       TEXT,
            metrics_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            started_at          TIMESTAMPTZ,
            finished_at         TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX idx_processing_jobs_owner_status ON processing_jobs(owner_user_id, status)")
    op.execute("CREATE INDEX idx_processing_jobs_exam ON processing_jobs(exam_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS processing_jobs CASCADE")
    op.execute("DROP TABLE IF EXISTS student_marks CASCADE")
    op.execute("DROP TABLE IF EXISTS exam_questions CASCADE")
    op.execute("DROP TABLE IF EXISTS exams CASCADE")
    op.execute("DROP TABLE IF EXISTS students CASCADE")
    op.execute("DROP TABLE IF EXISTS course_outcomes CASCADE")
    op.execute("DROP TABLE IF EXISTS subjects CASCADE")
    op.execute("DROP TABLE IF EXISTS users CASCADE")

    op.execute("DROP TYPE IF EXISTS job_status")
    op.execute("DROP TYPE IF EXISTS job_file_type")
    op.execute("DROP TYPE IF EXISTS exam_status")
    op.execute("DROP TYPE IF EXISTS user_role")
