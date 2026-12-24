from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select

from app.core.database import AsyncSessionLocal
from app.core.redis import get_redis
from app.core.storage import read_file_bytes
from app.models import (
    CourseOutcome,
    Exam,
    ExamQuestion,
    ExamStatus,
    JobStatus,
    ProcessingJob,
    Student,
    Subject,
)
from app.services.llm_client import (
    extract_course_policy,
    link_question_paper_cos,
    ocr_page_image,
)
from app.services.parsers import (
    extract_docx,
    extract_pdf_pages,
    parse_student_list,
    strip_repeated_headers_footers,
)


async def _extract_document_text(
    data: bytes,
    filename: str,
    strip_running_edges: bool = False,
) -> tuple[str, str, int, int]:
    """Python-first extraction -> per-page quality gate -> Vision LLM fallback for failed pages."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "docx":
        text, pages_total, method = extract_docx(data)
        return text, method, pages_total, 0
    if ext != "pdf":
        raise ValueError(f"Unsupported document format: .{ext}. Upload .pdf or .docx.")

    pages = extract_pdf_pages(data)
    pages_total = len(pages)
    ocr_count = 0
    texts: list[str] = []

    for page in pages:
        if page.passed_quality_gate:
            texts.append(page.text)
        else:
            if page.image_bytes is None:
                texts.append(page.text)
                continue
            ocr_text = await ocr_page_image(page.image_bytes)
            texts.append(ocr_text)
            ocr_count += 1

    if ocr_count == 0:
        method = "pymupdf_pdfplumber"
    elif ocr_count == pages_total:
        method = "vision_llm"
    else:
        method = "hybrid_vision_llm"

    if strip_running_edges:
        final_text = strip_repeated_headers_footers(texts)
    else:
        final_text = "\n\n".join(texts)

    return final_text, method, pages_total, ocr_count


async def process_student_list_job(ctx: dict[str, Any], job_id_str: str) -> None:
    job_id = UUID(job_id_str)
    async with AsyncSessionLocal() as db:
        job = (
            await db.execute(select(ProcessingJob).where(ProcessingJob.job_id == job_id))
        ).scalar_one_or_none()
        if job is None:
            return

        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            raw = read_file_bytes(job.file_storage_key)
            rows = parse_student_list(raw, job.original_filename)

            # Replace existing roster for the subject cleanly
            await db.execute(delete(Student).where(Student.subject_id == job.subject_id))
            for r in rows:
                db.add(
                    Student(
                        subject_id=job.subject_id,
                        sr_no=r["sr_no"],
                        roll_no=r["roll_no"],
                        sap_no=r["sap_no"],
                        full_name=r["full_name"],
                    )
                )

            job.status = JobStatus.COMPLETED
            job.extraction_method = "pandas_openpyxl"
            job.pages_total = 1
            job.pages_ocr_fallback = 0
            job.metrics_json = {"students_imported": len(rows)}
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            job = (
                await db.execute(select(ProcessingJob).where(ProcessingJob.job_id == job_id))
            ).scalar_one()
            job.status = JobStatus.FAILED
            job.error_message = str(exc)
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()


async def process_course_policy_job(ctx: dict[str, Any], job_id_str: str) -> None:
    job_id = UUID(job_id_str)
    async with AsyncSessionLocal() as db:
        job = (
            await db.execute(select(ProcessingJob).where(ProcessingJob.job_id == job_id))
        ).scalar_one_or_none()
        if job is None:
            return

        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            raw = read_file_bytes(job.file_storage_key)
            text, method, pages_total, ocr_count = await _extract_document_text(
                raw, job.original_filename, strip_running_edges=False
            )
            extracted = await extract_course_policy(text)
            banner = extracted.get("banner_metadata", {})
            cos = extracted.get("course_outcomes", [])

            subject = (
                await db.execute(select(Subject).where(Subject.id == job.subject_id))
            ).scalar_one()

            # Update banner fields only when non-empty in extracted policy
            for src_key, attr in [
                ("institute_name", "institute_name"),
                ("school_name", "school_name"),
                ("programme", "programme"),
                ("branch", "branch"),
                ("year", "year_of_study"),
                ("semester", "semester"),
                ("academic_year", "academic_year"),
                ("subject_name", "subject_name"),
                ("faculty_name", "faculty_name"),
            ]:
                val = str(banner.get(src_key) or "").strip()
                if val:
                    setattr(subject, attr, val)

            subject.policy_file_key = job.file_storage_key
            subject.raw_policy_text = text
            subject.metadata_json = extracted

            if cos:
                await db.execute(
                    delete(CourseOutcome).where(CourseOutcome.subject_id == subject.id)
                )
                seen_nums: set[int] = set()
                for c in cos:
                    num = int(c["co_number"])
                    if num < 1 or num > 12 or num in seen_nums:
                        continue
                    seen_nums.add(num)
                    db.add(
                        CourseOutcome(
                            subject_id=subject.id,
                            co_number=num,
                            co_code=c.get("co_code") or f"CO{num}",
                            description=c["description"],
                            blooms_level=c.get("blooms_level"),
                        )
                    )

            job.status = JobStatus.COMPLETED
            job.extraction_method = method
            job.pages_total = pages_total
            job.pages_ocr_fallback = ocr_count
            job.metrics_json = {"cos_extracted": len(cos)}
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()

            # Bust cached policy/CO metadata in Redis
            try:
                await get_redis().delete(f"subject:{subject.id}:policy_cos")
            except Exception:
                pass
        except Exception as exc:
            await db.rollback()
            job = (
                await db.execute(select(ProcessingJob).where(ProcessingJob.job_id == job_id))
            ).scalar_one()
            job.status = JobStatus.FAILED
            job.error_message = str(exc)
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()


async def process_question_paper_job(
    ctx: dict[str, Any],
    job_id_str: str,
    assessment_hint: str | None = None,
) -> None:
    job_id = UUID(job_id_str)
    async with AsyncSessionLocal() as db:
        job = (
            await db.execute(select(ProcessingJob).where(ProcessingJob.job_id == job_id))
        ).scalar_one_or_none()
        if job is None:
            return

        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            exam = (await db.execute(select(Exam).where(Exam.id == job.exam_id))).scalar_one()
            cos_rows = list(
                (
                    await db.execute(
                        select(CourseOutcome)
                        .where(CourseOutcome.subject_id == job.subject_id)
                        .order_by(CourseOutcome.co_number)
                    )
                ).scalars()
            )
            if not cos_rows:
                raise ValueError(
                    "No Course Outcomes found for this subject. Upload the Course Policy first."
                )

            raw = read_file_bytes(job.file_storage_key)
            text, method, pages_total, ocr_count = await _extract_document_text(
                raw, job.original_filename, strip_running_edges=True
            )
            cos_payload = [
                {"co_number": c.co_number, "co_code": c.co_code, "description": c.description}
                for c in cos_rows
            ]
            ai_result = await link_question_paper_cos(text, cos_payload, assessment_hint)

            detected_name = str(ai_result.get("assessment_name") or "").strip()
            exam.assessment_name = (
                (assessment_hint.strip() if assessment_hint else "") or detected_name or "Not detected"
            )[:150]
            raw_total = ai_result.get("total_paper_marks")
            if raw_total is not None and Decimal(str(raw_total)) > 0:
                exam.total_paper_marks = Decimal(str(raw_total))
            exam.raw_extracted_text = text
            exam.raw_ai_snapshot_json = ai_result
            exam.status = ExamStatus.PENDING_VERIFICATION

            await db.execute(delete(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
            extracted_qs = ai_result.get("questions", [])
            sum_marks = Decimal("0")
            for idx, q in enumerate(extracted_qs, start=1):
                mm = Decimal(str(q.get("max_marks") or 1))
                if mm <= 0:
                    mm = Decimal("1")
                sum_marks += mm
                db.add(
                    ExamQuestion(
                        exam_id=exam.id,
                        question_label=str(q.get("question") or f"Q.{idx}")[:30],
                        part_label=str(q.get("part") or "")[:30],
                        co_number=int(q.get("co") or cos_rows[0].co_number),
                        max_marks=mm,
                        display_order=idx,
                        co_source=str(q.get("co_source") or "inferred")[:20],
                    )
                )
            exam.has_optional_questions = sum_marks > exam.total_paper_marks

            job.status = JobStatus.COMPLETED
            job.extraction_method = method
            job.pages_total = pages_total
            job.pages_ocr_fallback = ocr_count
            job.metrics_json = {"questions_extracted": len(extracted_qs)}
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            job = (
                await db.execute(select(ProcessingJob).where(ProcessingJob.job_id == job_id))
            ).scalar_one()
            job.status = JobStatus.FAILED
            job.error_message = str(exc)
            job.finished_at = datetime.now(timezone.utc)
            if job.exam_id:
                exam = (
                    await db.execute(select(Exam).where(Exam.id == job.exam_id))
                ).scalar_one_or_none()
                if exam:
                    exam.status = ExamStatus.FAILED
            await db.commit()
