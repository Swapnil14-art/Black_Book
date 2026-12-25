import asyncio
import base64
import json
import random
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.core.config import get_settings

settings = get_settings()


# --- Pydantic Validation Models (enforced before saving to PostgreSQL) ---
class BannerMetadataModel(BaseModel):
    institute_name: str = ""
    school_name: str = ""
    programme: str = ""
    branch: str = ""
    year: str = ""
    semester: str = ""
    academic_year: str = ""
    subject_name: str = ""
    faculty_name: str = ""


class CourseOutcomeItemModel(BaseModel):
    co_number: int = Field(ge=1, le=12)
    co_code: str
    description: str
    blooms_level: str | None = None


class CoursePolicyExtractionModel(BaseModel):
    banner_metadata: BannerMetadataModel
    course_outcomes: list[CourseOutcomeItemModel] = Field(default_factory=list)


class QuestionItemModel(BaseModel):
    question: str = Field(min_length=1, max_length=30)
    part: str = Field(default="", max_length=30)
    co: int = Field(ge=1, le=12)
    max_marks: float = Field(gt=0)
    co_source: str = "inferred"


class QuestionPaperExtractionModel(BaseModel):
    assessment_name: str = ""
    total_paper_marks: float | None = None
    questions: list[QuestionItemModel] = Field(default_factory=list)


COURSE_POLICY_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["banner_metadata", "course_outcomes"],
    "properties": {
        "banner_metadata": {
            "type": "OBJECT",
            "required": [
                "institute_name",
                "school_name",
                "programme",
                "branch",
                "year",
                "semester",
                "academic_year",
                "subject_name",
                "faculty_name",
            ],
            "properties": {
                "institute_name": {"type": "STRING"},
                "school_name": {"type": "STRING"},
                "programme": {"type": "STRING"},
                "branch": {"type": "STRING"},
                "year": {"type": "STRING"},
                "semester": {"type": "STRING"},
                "academic_year": {"type": "STRING"},
                "subject_name": {"type": "STRING"},
                "faculty_name": {"type": "STRING"},
            },
        },
        "course_outcomes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["co_number", "co_code", "description"],
                "properties": {
                    "co_number": {"type": "INTEGER"},
                    "co_code": {"type": "STRING"},
                    "description": {"type": "STRING"},
                    "blooms_level": {"type": "STRING", "nullable": True},
                },
            },
        },
    },
}

QUESTION_PAPER_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["assessment_name", "total_paper_marks", "questions"],
    "properties": {
        "assessment_name": {"type": "STRING"},
        "total_paper_marks": {"type": "NUMBER", "nullable": True},
        "questions": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["question", "part", "co", "max_marks", "co_source"],
                "properties": {
                    "question": {"type": "STRING"},
                    "part": {"type": "STRING"},
                    "co": {"type": "INTEGER"},
                    "max_marks": {"type": "NUMBER"},
                    "co_source": {"type": "STRING"},
                },
            },
        },
    },
}


def looks_like_course_policy(text: str) -> bool:
    """Heuristic guard to catch when a Course Policy file was accidentally uploaded as a Question Paper."""
    lower = text.lower()
    hits = sum(
        1
        for marker in [
            "course policy",
            "vision and mission",
            "credit details",
            "course coordinator faculty",
            "program outcomes",
            "co-po mapping",
        ]
        if marker in lower
    )
    return hits >= 2


async def _post_with_retry(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    max_retries: int = 3,
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=90.0) as client:
        for attempt in range(max_retries):
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code < 400:
                return resp.json()
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_retries - 1:
                retry_after = resp.headers.get("Retry-After")
                delay = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else float(2**attempt)
                )
                await asyncio.sleep(delay + random.uniform(0.1, 0.5))
                continue
            raise RuntimeError(f"LLM API error ({resp.status_code}): {resp.text[:500]}")
    raise RuntimeError("LLM request exhausted retries")


def _strip_code_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        if s.endswith("```"):
            s = s[:-3]
    return s.strip()


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Parse JSON cleanly even if wrapped in code fences or brief surrounding text."""
    s = _strip_code_fences(raw)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(s[start : end + 1])
        raise


async def _call_text_json(
    prompt: str,
    gemini_schema: dict[str, Any],
    system_instruction: str = "",
) -> dict[str, Any]:
    if not settings.llm_api_key or "PASTE_YOUR_API_KEY" in settings.llm_api_key:
        raise RuntimeError(
            "LLM_API_KEY is not configured. Set a valid API key in the root .env file."
        )

    if settings.llm_provider == "openai_compatible":
        base = (settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        schema_str = json.dumps(gemini_schema, indent=2)
        sys_msg = (
            f"{system_instruction}\n"
            "Return ONLY raw JSON strictly matching this schema (no markdown, no explanation):\n"
            f"{schema_str}"
        ).strip()
        payload: dict[str, Any] = {
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "max_tokens": 4096,
        }
        try:
            data = await _post_with_retry(url, headers, payload)
        except RuntimeError as exc:
            # Groq reasoning models occasionally return json_validate_failed with empty failed_generation
            if "json_validate_failed" in str(exc):
                payload.pop("response_format", None)
                data = await _post_with_retry(url, headers, payload)
            else:
                raise
        content = data["choices"][0]["message"]["content"]
        return _extract_json_object(content)

    # Default: Gemini REST API with strict responseSchema & responseMimeType
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.llm_model}:generateContent?key={settings.llm_api_key}"
    )
    payload: dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": gemini_schema,
        },
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    data = await _post_with_retry(url, {"Content-Type": "application/json"}, payload)
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(_strip_code_fences(text))


def _ocr_with_tesseract(image_bytes: bytes) -> str:
    """Local CPU OCR fallback for scanned PDF pages (works without Vision API keys)."""
    import io

    import pytesseract
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes))
    # Preserve layout spacing so marks and CO columns remain aligned
    text = pytesseract.image_to_string(img, config="--oem 3 --psm 6")
    return text.strip()


async def ocr_page_image(image_bytes: bytes) -> str:
    """OCR fallback for scanned/corrupt PDF pages: Vision LLM when available, else Tesseract OCR."""
    if settings.ocr_fallback_mode.lower() in {"tesseract", "local"}:
        return await asyncio.to_thread(_ocr_with_tesseract, image_bytes)

    api_key = settings.effective_vision_api_key
    if not api_key or "PASTE_YOUR_API_KEY" in api_key:
        return await asyncio.to_thread(_ocr_with_tesseract, image_bytes)

    b64 = base64.b64encode(image_bytes).decode("ascii")
    prompt = (
        "Transcribe ALL text from this academic document page accurately. "
        "Reconstruct any tables as pipe-delimited Markdown tables. "
        "Preserve question numbers, sub-parts, CO tags, and marks verbatim. "
        "Do not add commentary."
    )

    try:
        if settings.llm_provider == "openai_compatible":
            base = (settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
            url = f"{base}/chat/completions"
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            payload = {
                "model": settings.vision_llm_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                        ],
                    }
                ],
                "temperature": 0,
            }
            data = await _post_with_retry(url, headers, payload)
            return str(data["choices"][0]["message"]["content"]).strip()

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{settings.vision_llm_model}:generateContent?key={api_key}"
        )
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "image/png", "data": b64}},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0},
        }
        data = await _post_with_retry(url, {"Content-Type": "application/json"}, payload)
        return str(data["candidates"][0]["content"]["parts"][0]["text"]).strip()
    except Exception:
        # Automatically fall back to local Tesseract OCR when the configured model is text-only
        return await asyncio.to_thread(_ocr_with_tesseract, image_bytes)


async def extract_course_policy(policy_text: str) -> dict[str, Any]:
    """Extract NMIMS banner metadata & Course Outcomes using structured JSON output."""
    system_instruction = (
        "Extract ONLY factual banner metadata and Course Outcomes (COs) from the university "
        "Course Policy. Never invent values; use empty string \"\" if absent."
    )
    prompt = f"<DOCUMENT>\n{policy_text[:45000]}\n</DOCUMENT>"
    raw = await _call_text_json(prompt, COURSE_POLICY_SCHEMA, system_instruction)
    validated = CoursePolicyExtractionModel.model_validate(raw)
    return validated.model_dump()


async def link_question_paper_cos(
    question_paper_text: str,
    course_outcomes: list[dict[str, Any]],
    assessment_hint: str | None = None,
) -> dict[str, Any]:
    """Deterministically link Question Paper parts to stored Course Outcomes (temperature=0)."""
    valid_co_nums = [int(c["co_number"]) for c in course_outcomes]
    cos_json = json.dumps(course_outcomes, ensure_ascii=False)
    hint_line = f"User assessment hint: {assessment_hint}\n" if assessment_hint else ""

    system_instruction = (
        "You extract ALL exam question labels from the ENTIRE question paper and map each question part to a valid Course Outcome (CO). "
        "Output ONLY valid JSON matching the schema with zero markdown or prose.\n"
        "CRITICAL RULES:\n"
        "- Extract EVERY SINGLE question and sub-part in the paper, including ALL optional, choice, extra, and OR questions (e.g., 'Attempt any 2 of 3', 'Q2 OR Q3'). "
        "DO NOT stop once marks reach total_paper_marks — the sum of extracted question max_marks is allowed and expected to EXCEED total_paper_marks when optional questions exist.\n"
        '- Keep "total_paper_marks" strictly as the maximum SCORABLE paper marks printed in the question paper heading/instructions (e.g., 10, 20, 50, 100), NOT the sum of all optional questions.\n'
        '- "question" MUST be ONLY the short label (e.g., "Q1", "Q.1", "Q2", "Q6"). NEVER include question text/prose.\n'
        '- "part" MUST be ONLY the sub-part label (e.g., "(a)", "(b)", "(bi)") or "" if none.\n'
        '- "max_marks" MUST be a positive number (> 0). If marks are shown only at the parent question level, split that parent question\'s marks evenly across its sub-parts (or split multi-CO tags like CO1,2 evenly across rows).\n'
        '- Example: {"assessment_name": "Mid Term Test-I", "total_paper_marks": 20, "questions": [{"question": "Q1", "part": "(a)", "co": 1, "max_marks": 2, "co_source": "explicit"}]}\n'
        '- If the text contains no exam questions (e.g., it is a Course Policy), return {"assessment_name": "", "total_paper_marks": null, "questions": []}.'
    )
    prompt = (
        f"{hint_line}"
        f"Valid CO numbers ONLY: {valid_co_nums}\n"
        f"Extract EVERY question and sub-part from start to end of the paper (including all optional/OR/extra questions). "
        f"Do NOT truncate to total_paper_marks. "
        f"Use exact ordered question/part labels (e.g. Q1, (a)). "
        f'Set co_source="explicit" if CO tag is printed, else "inferred".\n\n'
        f"[STORED_COURSE_OUTCOMES]\n{cos_json}\n\n"
        f"[EXTRACTED_QUESTION_PAPER_TEXT]\n{question_paper_text[:45000]}"
    )

    raw = await _call_text_json(prompt, QUESTION_PAPER_SCHEMA, system_instruction)
    validated = QuestionPaperExtractionModel.model_validate(raw)

    # Clamp any unexpected CO numbers defensively to valid_co_nums[0]
    valid_set = set(valid_co_nums)
    fallback_co = valid_co_nums[0] if valid_co_nums else 1
    for q in validated.questions:
        if q.co not in valid_set:
            q.co = fallback_co
            q.co_source = "inferred"

    return validated.model_dump()
