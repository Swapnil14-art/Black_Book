from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class UserRole(StrEnum):
    FACULTY = "faculty"
    ADMIN = "admin"


class ExamStatus(StrEnum):
    PROCESSING = "processing"
    PENDING_VERIFICATION = "pending_verification"
    DRAFT = "draft"
    COMPLETED = "completed"
    FAILED = "failed"


class JobFileType(StrEnum):
    STUDENT_LIST = "student_list"
    COURSE_POLICY = "course_policy"
    QUESTION_PAPER = "question_paper"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, name="user_role", values_callable=lambda e: [i.value for i in e]),
        nullable=False,
        server_default=UserRole.FACULTY.value,
    )
    department: Mapped[str | None] = mapped_column(String(150), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    subjects: Mapped[list["Subject"]] = relationship(back_populates="owner")


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = (
        Index("idx_subjects_owner", "owner_user_id"),
        Index("idx_subjects_academic_year", "academic_year", "semester"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    owner_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    institute_name: Mapped[str] = mapped_column(String(255), nullable=False)
    school_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    programme: Mapped[str] = mapped_column(String(100), nullable=False)
    branch: Mapped[str] = mapped_column(String(150), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(20), nullable=False)
    year_of_study: Mapped[str] = mapped_column(String(50), nullable=False)
    semester: Mapped[str] = mapped_column(String(50), nullable=False)
    subject_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    subject_name: Mapped[str] = mapped_column(String(255), nullable=False)
    faculty_name: Mapped[str] = mapped_column(String(255), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    policy_file_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_policy_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    owner: Mapped["User"] = relationship(back_populates="subjects")
    course_outcomes: Mapped[list["CourseOutcome"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan"
    )
    students: Mapped[list["Student"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan"
    )
    exams: Mapped[list["Exam"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan"
    )


class CourseOutcome(Base):
    __tablename__ = "course_outcomes"
    __table_args__ = (
        CheckConstraint("co_number >= 1 AND co_number <= 12", name="ck_course_outcomes_co_number"),
        UniqueConstraint("subject_id", "co_number", name="uq_course_outcomes_subject_co_number"),
        UniqueConstraint("subject_id", "co_code", name="uq_course_outcomes_subject_co_code"),
        Index("idx_course_outcomes_subject", "subject_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    subject_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    co_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    co_code: Mapped[str] = mapped_column(String(10), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    blooms_level: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    subject: Mapped["Subject"] = relationship(back_populates="course_outcomes")


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        CheckConstraint("sr_no >= 1", name="ck_students_sr_no"),
        UniqueConstraint("subject_id", "sap_no", name="uq_students_subject_sap_no"),
        UniqueConstraint("subject_id", "sr_no", name="uq_students_subject_sr_no"),
        Index("idx_students_subject_order", "subject_id", "sr_no"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    subject_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    sr_no: Mapped[int] = mapped_column(Integer, nullable=False)
    roll_no: Mapped[str] = mapped_column(String(50), nullable=False)
    sap_no: Mapped[str] = mapped_column(String(50), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    subject: Mapped["Subject"] = relationship(back_populates="students")


class Exam(Base):
    __tablename__ = "exams"
    __table_args__ = (
        CheckConstraint("total_paper_marks > 0", name="ck_exams_total_paper_marks"),
        Index("idx_exams_subject_status", "subject_id", "status"),
        Index("idx_exams_last_edited", text("last_edited_at DESC NULLS LAST")),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    subject_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    assessment_name: Mapped[str] = mapped_column(String(150), nullable=False)
    total_paper_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    has_optional_questions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    status: Mapped[ExamStatus] = mapped_column(
        SAEnum(ExamStatus, name="exam_status", values_callable=lambda e: [i.value for i in e]),
        nullable=False,
        server_default=ExamStatus.PROCESSING.value,
    )
    question_paper_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_ai_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    last_edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    subject: Mapped["Subject"] = relationship(back_populates="exams")
    questions: Mapped[list["ExamQuestion"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan"
    )
    marks: Mapped[list["StudentMark"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan"
    )
    answer_sheets: Mapped[list["ExamAnswerSheet"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan"
    )


class ExamQuestion(Base):
    __tablename__ = "exam_questions"
    __table_args__ = (
        CheckConstraint("co_number >= 1 AND co_number <= 12", name="ck_exam_questions_co_number"),
        CheckConstraint("max_marks > 0", name="ck_exam_questions_max_marks"),
        CheckConstraint("display_order >= 1", name="ck_exam_questions_display_order"),
        UniqueConstraint("exam_id", "display_order", name="uq_exam_questions_exam_display_order"),
        Index("idx_exam_questions_exam_order", "exam_id", "display_order"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    exam_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("exams.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_label: Mapped[str] = mapped_column(String(30), nullable=False)
    part_label: Mapped[str] = mapped_column(String(30), nullable=False, server_default=text("''"))
    co_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False)
    co_source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="explicit")
    is_optional_group: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    exam: Mapped["Exam"] = relationship(back_populates="questions")


class StudentMark(Base):
    __tablename__ = "student_marks"
    __table_args__ = (
        CheckConstraint(
            "marks_obtained IS NULL OR marks_obtained >= 0",
            name="ck_student_marks_non_negative",
        ),
        UniqueConstraint(
            "exam_id",
            "student_id",
            "question_id",
            name="uq_student_marks_exam_student_question",
        ),
        Index("idx_student_marks_exam", "exam_id"),
        Index("idx_student_marks_exam_student", "exam_id", "student_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    exam_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("exams.id", ondelete="CASCADE"),
        nullable=False,
    )
    student_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("exam_questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    marks_obtained: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    exam: Mapped["Exam"] = relationship(back_populates="marks")


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        Index("idx_processing_jobs_owner_status", "owner_user_id", "status"),
        Index("idx_processing_jobs_exam", "exam_id"),
    )

    job_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    owner_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
    )
    exam_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("exams.id", ondelete="CASCADE"),
        nullable=True,
    )
    file_type: Mapped[JobFileType] = mapped_column(
        SAEnum(JobFileType, name="job_file_type", values_callable=lambda e: [i.value for i in e]),
        nullable=False,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        SAEnum(JobStatus, name="job_status", values_callable=lambda e: [i.value for i in e]),
        nullable=False,
        server_default=JobStatus.QUEUED.value,
    )
    extraction_method: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pages_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pages_ocr_fallback: Mapped[int | None] = mapped_column(
        Integer, nullable=True, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExamAnswerSheet(Base):
    __tablename__ = "exam_answer_sheets"
    __table_args__ = (Index("idx_exam_answer_sheets_exam", "exam_id"),)

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    exam_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("exams.id", ondelete="CASCADE"),
        nullable=False,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    exam: Mapped["Exam"] = relationship(back_populates="answer_sheets")
