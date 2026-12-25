from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# --- Subjects ---
class SubjectCreate(BaseModel):
    institute_name: str = "SVKM's NMIMS"
    school_name: str | None = None
    programme: str = Field(min_length=1, max_length=100)
    branch: str = Field(min_length=1, max_length=150)
    academic_year: str = Field(min_length=1, max_length=20)
    year_of_study: str = Field(min_length=1, max_length=50)
    semester: str = Field(min_length=1, max_length=50)
    subject_code: str | None = None
    subject_name: str = Field(min_length=1, max_length=255)
    faculty_name: str = Field(min_length=1, max_length=255)


class CourseOutcomeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    co_number: int
    co_code: str
    description: str
    blooms_level: str | None = None


class SubjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    institute_name: str
    school_name: str | None
    programme: str
    branch: str
    academic_year: str
    year_of_study: str
    semester: str
    subject_code: str | None
    subject_name: str
    faculty_name: str
    student_count: int = 0
    co_count: int = 0
    created_at: datetime


# --- Jobs ---
class JobAcceptedResponse(BaseModel):
    job_id: UUID
    file_type: str
    status: str = "queued"
    status_url: str
    exam_id: UUID | None = None


class JobStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    job_id: UUID
    file_type: str
    status: str
    subject_id: UUID | None
    exam_id: UUID | None
    extraction_method: str | None
    pages_total: int | None
    pages_ocr_fallback: int | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None


# --- Verification & Questions ---
class QuestionVerifyItem(BaseModel):
    id: str | None = None
    question_label: str = Field(min_length=1, max_length=30)
    part_label: str = Field(default="", max_length=30)
    co_number: int = Field(ge=1, le=12)
    max_marks: float = Field(gt=0)
    display_order: int = Field(ge=1)
    is_optional_group: str | None = None


class VerificationUpdateRequest(BaseModel):
    assessment_name: str = Field(min_length=1, max_length=150)
    total_paper_marks: float = Field(gt=0)
    confirm_and_unlock: bool = True
    has_optional_questions: bool = False
    questions: list[QuestionVerifyItem] = Field(min_length=1)


# --- Marks Auto-Save ---
class MarkCellUpdate(BaseModel):
    student_id: UUID
    question_id: UUID
    marks_obtained: float | None = Field(default=None, ge=0)


class BatchMarksPatchRequest(BaseModel):
    updates: list[MarkCellUpdate] = Field(min_length=1, max_length=500)


class ExamListItem(BaseModel):
    id: UUID
    subject_id: UUID
    assessment_name: str
    total_paper_marks: float
    status: str
    students_entered: int
    students_total: int
    answer_sheet_count: int = 0
    last_edited_at: datetime | None
    created_at: datetime


class GenericMessageResponse(BaseModel):
    message: str
    data: dict[str, Any] | None = None
