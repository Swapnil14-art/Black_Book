from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CourseOutcome, Exam, ExamQuestion, Student, StudentMark, Subject

TWO_DP = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_DP, rounding=ROUND_HALF_UP)


async def fetch_exam_bundle(
    db: AsyncSession, exam_id: UUID
) -> tuple[Exam, Subject, list[CourseOutcome], list[ExamQuestion], list[Student], dict[tuple[UUID, UUID], Decimal | None]]:
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if exam is None:
        raise ValueError("Exam not found")

    subject = (await db.execute(select(Subject).where(Subject.id == exam.subject_id))).scalar_one()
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
    students = list(
        (
            await db.execute(
                select(Student)
                .where(Student.subject_id == subject.id)
                .order_by(Student.sr_no)
            )
        ).scalars()
    )
    marks_rows = (
        await db.execute(select(StudentMark).where(StudentMark.exam_id == exam.id))
    ).scalars()
    marks_map: dict[tuple[UUID, UUID], Decimal | None] = {
        (m.student_id, m.question_id): m.marks_obtained for m in marks_rows
    }
    return exam, subject, cos, questions, students, marks_map


async def compute_co_attainment(db: AsyncSession, exam_id: UUID) -> dict[str, Any]:
    """Single-source-of-truth CO attainment aggregator using exact Decimal arithmetic."""
    exam, subject, cos, questions, students, marks_map = await fetch_exam_bundle(db, exam_id)

    co_nums_set = {c.co_number for c in cos} | {q.co_number for q in questions}
    max_co = max(6, max(co_nums_set)) if co_nums_set else 6
    co_numbers = list(range(1, max_co + 1))

    # Weightage per CO (sum of max_marks of mapped questions)
    co_weightages: dict[int, Decimal] = {}
    questions_by_co: dict[int, list[ExamQuestion]] = {k: [] for k in co_numbers}
    for q in questions:
        questions_by_co.setdefault(q.co_number, []).append(q)

    for k in co_numbers:
        total_w = sum((Decimal(str(q.max_marks)) for q in questions_by_co.get(k, [])), Decimal("0"))
        co_weightages[k] = _q2(total_w)

    student_summaries: list[dict[str, Any]] = []
    for s in students:
        has_entered = any(
            marks_map.get((s.id, q.id)) is not None for q in questions
        )
        co_breakdown: dict[str, dict[str, float]] = {}
        for k in co_numbers:
            achieved = Decimal("0")
            for q in questions_by_co.get(k, []):
                m = marks_map.get((s.id, q.id))
                if m is not None:
                    achieved += Decimal(str(m))
            achieved = _q2(achieved)
            weightage = co_weightages[k]
            # Explicit division-by-zero guard
            if weightage > Decimal("0"):
                percent = _q2((achieved / weightage) * Decimal("100"))
            else:
                percent = Decimal("0.00")

            co_breakdown[f"CO{k}"] = {
                "achieved": float(achieved),
                "weightage": float(weightage),
                "percent": float(percent),
            }

        student_summaries.append(
            {
                "student_id": str(s.id),
                "sr_no": s.sr_no,
                "roll_no": s.roll_no,
                "sap_no": s.sap_no,
                "full_name": s.full_name,
                "has_entered_marks": has_entered,
                "co_breakdown": co_breakdown,
            }
        )

    return {
        "exam_id": str(exam.id),
        "status": exam.status.value,
        "assessment_name": exam.assessment_name,
        "total_paper_marks": float(_q2(Decimal(str(exam.total_paper_marks)))),
        "last_edited_at": exam.last_edited_at.isoformat() if exam.last_edited_at else None,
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
        "cos": [
            {
                "co_number": k,
                "label": f"CO{k}",
                "weightage": float(co_weightages[k]),
            }
            for k in co_numbers
        ],
        "students": student_summaries,
    }
