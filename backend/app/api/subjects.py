from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.storage import save_file_bytes
from app.core.workspace import get_workspace_user
from app.models import (
    CourseOutcome,
    Exam,
    ExamAnswerSheet,
    ExamStatus,
    JobFileType,
    JobStatus,
    ProcessingJob,
    Student,
    StudentMark,
    Subject,
)
from app.schemas.api import (
    CourseOutcomeOut,
    ExamListItem,
    JobAcceptedResponse,
    SubjectCreate,
    SubjectOut,
)

settings = get_settings()
router = APIRouter(prefix="/api/subjects", tags=["Subjects"])

ALLOWED_SPREADSHEET_EXTS = {".xlsx", ".xls", ".csv"}
ALLOWED_DOC_EXTS = {".pdf", ".docx"}


async def _enqueue(task_name: str, *args: Any) -> None:
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        await pool.enqueue_job(task_name, *args)
    finally:
        await pool.aclose()


def _validate_upload(filename: str, data: bytes, allowed_exts: set[str], max_bytes: int) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(allowed_exts))}",
        )
    if len(data) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB)",
        )


@router.get("", response_model=list[SubjectOut])
async def list_subjects(db: AsyncSession = Depends(get_db)) -> list[SubjectOut]:
    subjects = list((await db.execute(select(Subject).order_by(Subject.created_at.desc()))).scalars())

    out: list[SubjectOut] = []
    for subj in subjects:
        sc = (
            await db.execute(select(func.count(Student.id)).where(Student.subject_id == subj.id))
        ).scalar_one()
        cc = (
            await db.execute(
                select(func.count(CourseOutcome.id)).where(CourseOutcome.subject_id == subj.id)
            )
        ).scalar_one()
        item = SubjectOut.model_validate(subj)
        item.student_count = int(sc)
        item.co_count = int(cc)
        out.append(item)
    return out


@router.post("", response_model=SubjectOut, status_code=status.HTTP_201_CREATED)
async def create_subject(
    payload: SubjectCreate,
    db: AsyncSession = Depends(get_db),
) -> SubjectOut:
    owner = await get_workspace_user(db)
    subject = Subject(
        owner_user_id=owner.id,
        institute_name=payload.institute_name.strip(),
        school_name=payload.school_name.strip() if payload.school_name else None,
        programme=payload.programme.strip(),
        branch=payload.branch.strip(),
        academic_year=payload.academic_year.strip(),
        year_of_study=payload.year_of_study.strip(),
        semester=payload.semester.strip(),
        subject_code=payload.subject_code.strip() if payload.subject_code else None,
        subject_name=payload.subject_name.strip(),
        faculty_name=payload.faculty_name.strip(),
    )
    db.add(subject)
    await db.commit()
    await db.refresh(subject)
    return SubjectOut.model_validate(subject)


@router.get("/{subject_id}")
async def get_subject_detail(
    subject_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    subject = (
        await db.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    cos = list(
        (
            await db.execute(
                select(CourseOutcome)
                .where(CourseOutcome.subject_id == subject.id)
                .order_by(CourseOutcome.co_number)
            )
        ).scalars()
    )
    sc = (
        await db.execute(select(func.count(Student.id)).where(Student.subject_id == subject.id))
    ).scalar_one()

    subj_out = SubjectOut.model_validate(subject)
    subj_out.student_count = int(sc)
    subj_out.co_count = len(cos)

    return {
        "subject": subj_out.model_dump(mode="json"),
        "course_outcomes": [CourseOutcomeOut.model_validate(c).model_dump() for c in cos],
    }


@router.get("/{subject_id}/exams", response_model=list[ExamListItem])
async def list_subject_exams(
    subject_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> list[ExamListItem]:
    subject = (
        await db.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    students_total = int(
        (
            await db.execute(select(func.count(Student.id)).where(Student.subject_id == subject.id))
        ).scalar_one()
    )
    exams = list(
        (
            await db.execute(
                select(Exam).where(Exam.subject_id == subject.id).order_by(Exam.created_at.desc())
            )
        ).scalars()
    )

    items: list[ExamListItem] = []
    for ex in exams:
        entered = int(
            (
                await db.execute(
                    select(func.count(func.distinct(StudentMark.student_id))).where(
                        StudentMark.exam_id == ex.id,
                        StudentMark.marks_obtained.is_not(None),
                    )
                )
            ).scalar_one()
        )
        sheet_count = int(
            (
                await db.execute(
                    select(func.count(ExamAnswerSheet.id)).where(ExamAnswerSheet.exam_id == ex.id)
                )
            ).scalar_one()
        )
        items.append(
            ExamListItem(
                id=ex.id,
                subject_id=ex.subject_id,
                assessment_name=ex.assessment_name,
                total_paper_marks=float(ex.total_paper_marks),
                status=ex.status.value,
                students_entered=entered,
                students_total=students_total,
                answer_sheet_count=sheet_count,
                last_edited_at=ex.last_edited_at,
                created_at=ex.created_at,
            )
        )
    return items


@router.post(
    "/{subject_id}/students/upload",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_student_list(
    subject_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> JobAcceptedResponse:
    subject = (
        await db.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    data = await file.read()
    filename = file.filename or "students.xlsx"
    _validate_upload(filename, data, ALLOWED_SPREADSHEET_EXTS, settings.max_spreadsheet_bytes)

    owner = await get_workspace_user(db)
    storage_key = save_file_bytes(data, f"subjects/{subject.id}/students", filename)
    job = ProcessingJob(
        owner_user_id=owner.id,
        subject_id=subject.id,
        file_type=JobFileType.STUDENT_LIST,
        original_filename=filename[:255],
        file_storage_key=storage_key,
        status=JobStatus.QUEUED,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await _enqueue("process_student_list_job", str(job.job_id))
    return JobAcceptedResponse(
        job_id=job.job_id,
        file_type=job.file_type.value,
        status=job.status.value,
        status_url=f"/api/jobs/{job.job_id}",
    )


@router.post(
    "/{subject_id}/course-policy/upload",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_course_policy(
    subject_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> JobAcceptedResponse:
    subject = (
        await db.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    data = await file.read()
    filename = file.filename or "course_policy.pdf"
    _validate_upload(filename, data, ALLOWED_DOC_EXTS, settings.max_document_bytes)

    owner = await get_workspace_user(db)
    storage_key = save_file_bytes(data, f"subjects/{subject.id}/policy", filename)
    job = ProcessingJob(
        owner_user_id=owner.id,
        subject_id=subject.id,
        file_type=JobFileType.COURSE_POLICY,
        original_filename=filename[:255],
        file_storage_key=storage_key,
        status=JobStatus.QUEUED,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await _enqueue("process_course_policy_job", str(job.job_id))
    return JobAcceptedResponse(
        job_id=job.job_id,
        file_type=job.file_type.value,
        status=job.status.value,
        status_url=f"/api/jobs/{job.job_id}",
    )


@router.post(
    "/{subject_id}/exams/upload",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_question_paper(
    subject_id: UUID,
    file: UploadFile = File(...),
    assessment_name: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
) -> JobAcceptedResponse:
    subject = (
        await db.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    data = await file.read()
    filename = file.filename or "question_paper.pdf"
    _validate_upload(filename, data, ALLOWED_DOC_EXTS, settings.max_document_bytes)

    owner = await get_workspace_user(db)
    storage_key = save_file_bytes(data, f"subjects/{subject.id}/exams", filename)
    exam = Exam(
        subject_id=subject.id,
        assessment_name=(assessment_name.strip() if assessment_name else "Processing Exam")[:150],
        total_paper_marks=Decimal("100"),
        status=ExamStatus.PROCESSING,
        question_paper_key=storage_key,
    )
    db.add(exam)
    await db.flush()

    job = ProcessingJob(
        owner_user_id=owner.id,
        subject_id=subject.id,
        exam_id=exam.id,
        file_type=JobFileType.QUESTION_PAPER,
        original_filename=filename[:255],
        file_storage_key=storage_key,
        status=JobStatus.QUEUED,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await _enqueue("process_question_paper_job", str(job.job_id), assessment_name)
    return JobAcceptedResponse(
        job_id=job.job_id,
        exam_id=exam.id,
        file_type=job.file_type.value,
        status=job.status.value,
        status_url=f"/api/jobs/{job.job_id}",
    )
