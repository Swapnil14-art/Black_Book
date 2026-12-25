from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import io
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.core.storage import delete_file_bytes, read_file_bytes, save_file_bytes
from app.models import (
    CourseOutcome,
    Exam,
    ExamAnswerSheet,
    ExamQuestion,
    ExamStatus,
    ProcessingJob,
    Student,
    StudentMark,
    Subject,
)
from app.schemas.api import BatchMarksPatchRequest, VerificationUpdateRequest
from app.services.co_aggregator import compute_co_attainment, fetch_exam_bundle
from app.services.llm_client import link_question_paper_cos, looks_like_course_policy
from app.workers.tasks import _extract_document_text
from app.services.exporter import (
    build_dual_co_attainment_xlsx,
    build_raw_marks_xlsx,
    render_co_attainment_pdf,
    render_raw_marks_pdf,
    sanitize_filename,
)

router = APIRouter(prefix="/api/exams", tags=["Exams"])


def _cache_hash(exam_id: UUID, last_edited_at: datetime | None) -> str:
    raw = f"{exam_id}:{last_edited_at.isoformat() if last_edited_at else 'none'}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


async def _load_exam(db: AsyncSession, exam_id: UUID) -> tuple[Exam, Subject]:
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    subject = (await db.execute(select(Subject).where(Subject.id == exam.subject_id))).scalar_one()
    return exam, subject


@router.get("/{exam_id}/verification")
async def get_exam_verification(
    exam_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, subject = await _load_exam(db, exam_id)
    cos = list(
        (
            await db.execute(
                select(CourseOutcome)
                .where(CourseOutcome.subject_id == subject.id)
                .order_by(CourseOutcome.co_number)
            )
        ).scalars()
    )
    questions = list(
        (
            await db.execute(
                select(ExamQuestion)
                .where(ExamQuestion.exam_id == exam.id)
                .order_by(ExamQuestion.display_order)
            )
        ).scalars()
    )
    sum_marks = sum((float(q.max_marks) for q in questions), 0.0)
    orig_job = (
        await db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.exam_id == exam.id)
            .order_by(ProcessingJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    raw_text = exam.raw_extracted_text or ""
    warning: str | None = None
    if len(questions) == 0:
        if looks_like_course_policy(raw_text):
            warning = (
                "The uploaded file looks like a Course Policy, not a Question Paper. "
                "0 questions detected. Please upload the actual Question Paper under Phase 2."
            )
        else:
            warning = (
                "0 question parts were detected from this document. "
                "Inspect the extracted Question Paper text below or add rows manually."
            )

    snap = exam.raw_ai_snapshot_json or {}
    detected_total = snap.get("total_paper_marks")
    ui_total = float(detected_total) if detected_total is not None and float(detected_total) > 0 else (
        float(exam.total_paper_marks) if questions else None
    )
    ui_assessment = (
        exam.assessment_name if exam.assessment_name not in {"Processing Exam", "Not detected"} else ""
    )

    return {
        "exam_id": str(exam.id),
        "status": exam.status.value,
        "question_paper_filename": orig_job.original_filename if orig_job else "",
        "assessment_name": ui_assessment,
        "total_paper_marks": ui_total,
        "sum_of_question_marks": round(sum_marks, 2),
        "has_optional_questions": exam.has_optional_questions,
        "warning": warning,
        "available_cos": [
            {"co_number": c.co_number, "co_code": c.co_code, "description": c.description}
            for c in cos
        ],
        "questions": [
            {
                "id": str(q.id),
                "question_label": q.question_label,
                "part_label": q.part_label,
                "co_number": q.co_number,
                "max_marks": float(q.max_marks),
                "display_order": q.display_order,
                "co_source": q.co_source,
                "is_optional_group": q.is_optional_group,
            }
            for q in questions
        ],
        "raw_extracted_text": raw_text,
    }


@router.put("/{exam_id}/verification")
async def update_exam_verification(
    exam_id: UUID,
    payload: VerificationUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, subject = await _load_exam(db, exam_id)
    valid_cos = {
        int(c)
        for c in (
            await db.execute(
                select(CourseOutcome.co_number).where(CourseOutcome.subject_id == subject.id)
            )
        ).scalars()
    }
    if valid_cos:
        bad = [q.co_number for q in payload.questions if q.co_number not in valid_cos]
        if bad:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid CO numbers for this subject: {sorted(set(bad))}. Valid COs: {sorted(valid_cos)}",
            )

    exam.assessment_name = payload.assessment_name.strip()
    exam.total_paper_marks = Decimal(str(payload.total_paper_marks))
    exam.has_optional_questions = payload.has_optional_questions

    # Replace question columns cleanly and preserve IDs only when matching existing UUIDs
    existing_qs = {
        str(q.id): q
        for q in (
            await db.execute(select(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
        ).scalars()
    }
    keep_ids: set[UUID] = set()
    ordered = sorted(payload.questions, key=lambda x: x.display_order)

    # First move existing display_order out of the way to avoid unique constraint collision
    for idx, q_obj in enumerate(existing_qs.values(), start=10000):
        q_obj.display_order = idx
    await db.flush()

    for idx, item in enumerate(ordered, start=1):
        if item.id and item.id in existing_qs:
            q_obj = existing_qs[item.id]
            q_obj.question_label = item.question_label.strip()
            q_obj.part_label = item.part_label.strip()
            q_obj.co_number = item.co_number
            q_obj.max_marks = Decimal(str(item.max_marks))
            q_obj.display_order = idx
            q_obj.is_optional_group = item.is_optional_group
            q_obj.co_source = "manual"
            keep_ids.add(q_obj.id)
        else:
            new_q = ExamQuestion(
                exam_id=exam.id,
                question_label=item.question_label.strip(),
                part_label=item.part_label.strip(),
                co_number=item.co_number,
                max_marks=Decimal(str(item.max_marks)),
                display_order=idx,
                co_source="manual",
                is_optional_group=item.is_optional_group,
            )
            db.add(new_q)
            await db.flush()
            keep_ids.add(new_q.id)

    for existing_id_str, q_obj in existing_qs.items():
        if q_obj.id not in keep_ids:
            await db.execute(delete(ExamQuestion).where(ExamQuestion.id == q_obj.id))

    now = datetime.now(timezone.utc)
    if payload.confirm_and_unlock:
        exam.verified_at = now
        if exam.status in {ExamStatus.PENDING_VERIFICATION, ExamStatus.PROCESSING}:
            exam.status = ExamStatus.DRAFT
    exam.last_edited_at = now
    await db.commit()

    return {
        "exam_id": str(exam.id),
        "status": exam.status.value,
        "verified_at": exam.verified_at.isoformat() if exam.verified_at else None,
        "question_count": len(ordered),
    }


@router.post("/{exam_id}/reanalyze-co")
async def reanalyze_exam_co_mapping(
    exam_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Re-run document parsing (if needed) + LLM CO-linking for an exam and refresh verification rows."""
    exam, subject = await _load_exam(db, exam_id)
    cos = list(
        (
            await db.execute(
                select(CourseOutcome)
                .where(CourseOutcome.subject_id == subject.id)
                .order_by(CourseOutcome.co_number)
            )
        ).scalars()
    )
    if not cos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Course Outcomes found for this subject. Upload the Course Policy first.",
        )

    # Always re-extract from the stored source file when available so parser improvements apply
    text = exam.raw_extracted_text or ""
    if exam.question_paper_key:
        try:
            raw_bytes = read_file_bytes(exam.question_paper_key)
            ext_name = exam.question_paper_key.split("/")[-1]
            text, _, _, _ = await _extract_document_text(
                raw_bytes, ext_name, strip_running_edges=True
            )
            exam.raw_extracted_text = text
        except Exception as exc:
            if not text:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to read stored question paper: {exc}",
                ) from exc

    if not text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No extracted text available for this exam.",
        )

    cos_payload = [
        {"co_number": c.co_number, "co_code": c.co_code, "description": c.description}
        for c in cos
    ]
    ai_result = await link_question_paper_cos(
        text,
        cos_payload,
        assessment_hint=exam.assessment_name
        if exam.assessment_name not in {"Processing Exam", "Not detected"}
        else None,
    )

    detected_name = str(ai_result.get("assessment_name") or "").strip()
    exam.assessment_name = detected_name or "Not detected"
    raw_total = ai_result.get("total_paper_marks")
    if raw_total is not None and Decimal(str(raw_total)) > 0:
        exam.total_paper_marks = Decimal(str(raw_total))
    exam.raw_ai_snapshot_json = ai_result
    exam.last_edited_at = datetime.now(timezone.utc)

    await db.execute(delete(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
    extracted_qs = ai_result.get("questions", [])
    new_questions: list[ExamQuestion] = []
    sum_marks = Decimal("0")
    for idx, q in enumerate(extracted_qs, start=1):
        mm = Decimal(str(q.get("max_marks") or 1))
        if mm <= 0:
            mm = Decimal("1")
        sum_marks += mm
        q_obj = ExamQuestion(
            exam_id=exam.id,
            question_label=str(q.get("question") or f"Q.{idx}")[:30],
            part_label=str(q.get("part") or "")[:30],
            co_number=int(q.get("co") or cos[0].co_number),
            max_marks=mm,
            display_order=idx,
            co_source=str(q.get("co_source") or "inferred")[:20],
        )
        db.add(q_obj)
        new_questions.append(q_obj)

    exam.has_optional_questions = sum_marks > exam.total_paper_marks
    await db.commit()
    for q_obj in new_questions:
        await db.refresh(q_obj)

    orig_job = (
        await db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.exam_id == exam.id)
            .order_by(ProcessingJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    warning: str | None = None
    if len(new_questions) == 0:
        if looks_like_course_policy(text):
            warning = (
                "The uploaded file looks like a Course Policy, not a Question Paper. "
                "0 questions detected. Please upload the actual Question Paper under Phase 2."
            )
        else:
            warning = (
                "0 question parts were detected from this document. "
                "Inspect the extracted Question Paper text below or add rows manually."
            )

    ui_total = float(raw_total) if raw_total is not None and float(raw_total) > 0 else None
    return {
        "exam_id": str(exam.id),
        "status": exam.status.value,
        "question_paper_filename": orig_job.original_filename if orig_job else "",
        "assessment_name": detected_name,
        "total_paper_marks": ui_total,
        "sum_of_question_marks": float(sum_marks),
        "has_optional_questions": exam.has_optional_questions,
        "warning": warning,
        "available_cos": cos_payload,
        "questions": [
            {
                "id": str(q.id),
                "question_label": q.question_label,
                "part_label": q.part_label,
                "co_number": q.co_number,
                "max_marks": float(q.max_marks),
                "display_order": q.display_order,
                "co_source": q.co_source,
                "is_optional_group": q.is_optional_group,
            }
            for q in new_questions
        ],
        "raw_extracted_text": exam.raw_extracted_text or "",
    }


@router.get("/{exam_id}/grid")
async def get_exam_grid(
    exam_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, subject = await _load_exam(db, exam_id)
    if exam.status == ExamStatus.PENDING_VERIFICATION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Exam questions must be verified before opening the marks entry grid.",
        )

    _, _, _, questions, students, marks_map = await fetch_exam_bundle(db, exam.id)

    marks_nested: dict[str, dict[str, float]] = {}
    students_entered = 0
    for s in students:
        s_dict: dict[str, float] = {}
        for q in questions:
            val = marks_map.get((s.id, q.id))
            if val is not None:
                s_dict[str(q.id)] = float(val)
        if s_dict:
            students_entered += 1
        marks_nested[str(s.id)] = s_dict

    return {
        "exam": {
            "id": str(exam.id),
            "status": exam.status.value,
            "assessment_name": exam.assessment_name,
            "total_paper_marks": float(exam.total_paper_marks),
            "last_edited_at": exam.last_edited_at.isoformat() if exam.last_edited_at else None,
            "progress": {
                "students_entered": students_entered,
                "students_total": len(students),
            },
        },
        "banner": {
            "institute_name": subject.institute_name,
            "school_name": subject.school_name or "",
            "programme": subject.programme,
            "branch": subject.branch,
            "year": subject.year_of_study,
            "semester": subject.semester,
            "academic_year": subject.academic_year,
            "subject_name": subject.subject_name,
            "faculty_name": subject.faculty_name,
        },
        "questions": [
            {
                "id": str(q.id),
                "question_label": q.question_label,
                "part_label": q.part_label,
                "co_number": q.co_number,
                "max_marks": float(q.max_marks),
                "display_order": q.display_order,
            }
            for q in questions
        ],
        "students": [
            {
                "id": str(s.id),
                "sr_no": s.sr_no,
                "roll_no": s.roll_no,
                "sap_no": s.sap_no,
                "full_name": s.full_name,
            }
            for s in students
        ],
        "marks": marks_nested,
    }


@router.patch("/{exam_id}/marks")
async def patch_exam_marks(
    exam_id: UUID,
    payload: BatchMarksPatchRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, subject = await _load_exam(db, exam_id)
    if exam.status == ExamStatus.PENDING_VERIFICATION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Exam questions must be verified before saving marks.",
        )

    q_max_map = {
        q.id: Decimal(str(q.max_marks))
        for q in (
            await db.execute(select(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
        ).scalars()
    }
    valid_students = set(
        (await db.execute(select(Student.id).where(Student.subject_id == subject.id))).scalars()
    )

    errors: list[dict[str, Any]] = []
    values_to_upsert: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)

    # Sort deterministically by (student_id, question_id) to prevent deadlocks
    sorted_updates = sorted(
        payload.updates, key=lambda u: (str(u.student_id), str(u.question_id))
    )
    for item in sorted_updates:
        if item.student_id not in valid_students:
            errors.append(
                {
                    "student_id": str(item.student_id),
                    "question_id": str(item.question_id),
                    "error": "Student does not belong to this subject",
                }
            )
            continue
        max_m = q_max_map.get(item.question_id)
        if max_m is None:
            errors.append(
                {
                    "student_id": str(item.student_id),
                    "question_id": str(item.question_id),
                    "error": "Question does not belong to this exam",
                }
            )
            continue
        dec_val: Decimal | None = None
        if item.marks_obtained is not None:
            dec_val = Decimal(str(item.marks_obtained))
            if dec_val < Decimal("0") or dec_val > max_m:
                errors.append(
                    {
                        "student_id": str(item.student_id),
                        "question_id": str(item.question_id),
                        "error": f"Marks must be between 0 and {max_m}",
                    }
                )
                continue

        values_to_upsert.append(
            {
                "exam_id": exam.id,
                "student_id": item.student_id,
                "question_id": item.question_id,
                "marks_obtained": dec_val,
                "updated_at": now,
            }
        )

    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "One or more cells failed validation", "errors": errors},
        )

    stmt = pg_insert(StudentMark).values(values_to_upsert)
    stmt = stmt.on_conflict_do_update(
        index_elements=["exam_id", "student_id", "question_id"],
        set_={
            "marks_obtained": stmt.excluded.marks_obtained,
            "updated_at": stmt.excluded.updated_at,
        },
    )
    await db.execute(stmt)

    exam.last_edited_at = now
    if exam.status == ExamStatus.PROCESSING:
        exam.status = ExamStatus.DRAFT
    await db.commit()

    students_total = int(
        (
            await db.execute(select(func.count(Student.id)).where(Student.subject_id == subject.id))
        ).scalar_one()
    )
    students_entered = int(
        (
            await db.execute(
                select(func.count(func.distinct(StudentMark.student_id))).where(
                    StudentMark.exam_id == exam.id,
                    StudentMark.marks_obtained.is_not(None),
                )
            )
        ).scalar_one()
    )

    return {
        "saved_count": len(values_to_upsert),
        "last_edited_at": now.isoformat(),
        "progress": {
            "students_entered": students_entered,
            "students_total": students_total,
        },
    }


@router.post("/{exam_id}/complete")
async def toggle_exam_complete(
    exam_id: UUID,
    completed: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, _ = await _load_exam(db, exam_id)
    if completed:
        exam.status = ExamStatus.COMPLETED
        exam.completed_at = datetime.now(timezone.utc)
    else:
        exam.status = ExamStatus.DRAFT
        exam.completed_at = None
    await db.commit()
    return {"exam_id": str(exam.id), "status": exam.status.value}


@router.delete("/{exam_id}")
async def delete_exam(
    exam_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, _ = await _load_exam(db, exam_id)
    await db.delete(exam)
    await db.commit()
    return {"deleted": True, "exam_id": str(exam_id)}


MAX_ANSWER_SHEETS_PER_EXAM = 5
ALLOWED_ANSWER_SHEET_EXTS = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}


@router.get("/{exam_id}/answer-sheets")
async def list_answer_sheets(
    exam_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, _ = await _load_exam(db, exam_id)
    sheets = list(
        (
            await db.execute(
                select(ExamAnswerSheet)
                .where(ExamAnswerSheet.exam_id == exam.id)
                .order_by(ExamAnswerSheet.uploaded_at.desc())
            )
        ).scalars()
    )
    return {
        "exam_id": str(exam.id),
        "max_allowed": MAX_ANSWER_SHEETS_PER_EXAM,
        "count": len(sheets),
        "items": [
            {
                "id": str(s.id),
                "original_filename": s.original_filename,
                "content_type": s.content_type,
                "file_size": s.file_size,
                "uploaded_at": s.uploaded_at.isoformat(),
            }
            for s in sheets
        ],
    }


@router.post("/{exam_id}/answer-sheets", status_code=status.HTTP_201_CREATED)
async def upload_answer_sheet(
    exam_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    exam, _ = await _load_exam(db, exam_id)

    current_count = int(
        (
            await db.execute(
                select(func.count(ExamAnswerSheet.id)).where(ExamAnswerSheet.exam_id == exam.id)
            )
        ).scalar_one()
    )
    if current_count >= MAX_ANSWER_SHEETS_PER_EXAM:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_ANSWER_SHEETS_PER_EXAM} answer sheet files allowed per exam.",
        )

    filename = (file.filename or "answer_sheet.pdf").strip()
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext not in ALLOWED_ANSWER_SHEET_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF (.pdf) and Word (.doc, .docx) files are allowed.",
        )

    data = await file.read()
    if len(data) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(data) > settings.max_document_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds max allowed size ({settings.max_document_bytes // (1024 * 1024)} MB).",
        )

    content_type = ALLOWED_ANSWER_SHEET_EXTS[ext]
    storage_key = save_file_bytes(data, f"exams/{exam.id}/answer_sheets", filename)
    sheet = ExamAnswerSheet(
        exam_id=exam.id,
        original_filename=filename[:255],
        content_type=content_type,
        file_size=len(data),
        file_storage_key=storage_key,
    )
    db.add(sheet)
    await db.commit()
    await db.refresh(sheet)

    return {
        "id": str(sheet.id),
        "original_filename": sheet.original_filename,
        "content_type": sheet.content_type,
        "file_size": sheet.file_size,
        "uploaded_at": sheet.uploaded_at.isoformat(),
    }


@router.get("/{exam_id}/answer-sheets/{sheet_id}/file")
async def get_answer_sheet_file(
    exam_id: UUID,
    sheet_id: UUID,
    download: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    await _load_exam(db, exam_id)
    sheet = (
        await db.execute(
            select(ExamAnswerSheet).where(
                ExamAnswerSheet.id == sheet_id,
                ExamAnswerSheet.exam_id == exam_id,
            )
        )
    ).scalar_one_or_none()
    if sheet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Answer sheet not found.")

    try:
        data = await run_in_threadpool(read_file_bytes, sheet.file_storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    disposition = "attachment" if download else "inline"
    safe_name = sanitize_filename(sheet.original_filename)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=sheet.content_type,
        headers={"Content-Disposition": f'{disposition}; filename="{safe_name}"'},
    )


@router.delete("/{exam_id}/answer-sheets/{sheet_id}")
async def delete_answer_sheet(
    exam_id: UUID,
    sheet_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await _load_exam(db, exam_id)
    sheet = (
        await db.execute(
            select(ExamAnswerSheet).where(
                ExamAnswerSheet.id == sheet_id,
                ExamAnswerSheet.exam_id == exam_id,
            )
        )
    ).scalar_one_or_none()
    if sheet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Answer sheet not found.")

    storage_key = sheet.file_storage_key
    await db.delete(sheet)
    await db.commit()
    await run_in_threadpool(delete_file_bytes, storage_key)
    return {"deleted": True, "id": str(sheet_id)}


@router.get("/{exam_id}/co-summary")
async def get_co_summary(
    exam_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam, _ = await _load_exam(db, exam_id)
    cache_key = f"exam:{exam.id}:co_summary:{_cache_hash(exam.id, exam.last_edited_at)}"

    try:
        cached = await get_redis().get(cache_key)
        if cached:
            return json.loads(cached)
    except Exception:
        pass

    summary = await compute_co_attainment(db, exam.id)

    try:
        await get_redis().setex(cache_key, 21600, json.dumps(summary))
    except Exception:
        pass
    return summary


@router.get("/{exam_id}/export")
async def export_exam_sheet(
    exam_id: UUID,
    format: str = Query(default="xlsx", pattern="^(xlsx|pdf)$"),
    type: str = Query(default="co_attainment", pattern="^(raw_marks|co_attainment)$"),
    paper_size: str | None = Query(default=None, pattern="^(a3|a4)$"),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    exam, subject = await _load_exam(db, exam_id)
    _, _, _, questions, students, marks_map = await fetch_exam_bundle(db, exam.id)

    q_dicts = [
        {
            "id": str(q.id),
            "question_label": q.question_label,
            "part_label": q.part_label,
            "co_number": q.co_number,
            "max_marks": float(q.max_marks),
        }
        for q in questions
    ]
    s_dicts = [
        {
            "id": str(s.id),
            "sr_no": s.sr_no,
            "roll_no": s.roll_no,
            "sap_no": s.sap_no,
            "full_name": s.full_name,
        }
        for s in students
    ]
    marks_lookup = {
        (str(sid), str(qid)): (float(v) if v is not None else None)
        for (sid, qid), v in marks_map.items()
    }
    banner = {
        "institute_name": subject.institute_name,
        "school_name": subject.school_name or "",
        "programme": subject.programme,
        "branch": subject.branch,
        "year": subject.year_of_study,
        "semester": subject.semester,
        "academic_year": subject.academic_year,
        "subject_name": subject.subject_name,
        "faculty_name": subject.faculty_name,
    }

    base_name = sanitize_filename(
        f"{subject.subject_name}_{exam.assessment_name}_{'CO_Attainment' if type == 'co_attainment' else 'Marks'}"
    )

    if format == "xlsx":
        if type == "co_attainment":
            co_summary = await compute_co_attainment(db, exam.id)
            file_bytes = await run_in_threadpool(
                build_dual_co_attainment_xlsx, co_summary, q_dicts, s_dicts, marks_lookup
            )
        else:
            file_bytes = await run_in_threadpool(
                build_raw_marks_xlsx,
                banner,
                exam.assessment_name,
                float(exam.total_paper_marks),
                q_dicts,
                s_dicts,
                marks_lookup,
            )
        return StreamingResponse(
            io.BytesIO(file_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{base_name}.xlsx"'},
        )

    # PDF export
    try:
        if type == "co_attainment":
            co_summary = await compute_co_attainment(db, exam.id)
            pdf_bytes = await run_in_threadpool(render_co_attainment_pdf, co_summary, paper_size)
        else:
            pdf_bytes = await run_in_threadpool(
                render_raw_marks_pdf,
                banner,
                exam.assessment_name,
                float(exam.total_paper_marks),
                q_dicts,
                s_dicts,
                marks_lookup,
                paper_size,
            )
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"WeasyPrint native libraries (GTK/Pango) missing on host OS: {exc}",
        ) from exc

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{base_name}.pdf"'},
    )
