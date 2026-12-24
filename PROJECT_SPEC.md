# CO-PO Marks Entry Sheet Generator & Web Workspace — System Specification

| Document Field | Value |
| :--- | :--- |
| **Version** | `1.2.0` |
| **Status** | Production-Ready Architecture Specification |
| **Target Format** | SVKM's NMIMS CO-PO Marks Entry Sheet |
| **Concurrency Target** | 30+ parallel active faculty users (non-blocking document & export pipeline) |
| **Primary Stack** | Next.js (React) + AG Grid · FastAPI · ARQ/Celery + Redis · PostgreSQL · S3/R2 |

---

## Table of Contents

1. [Project Overview & Core Goal](#1-project-overview--core-goal)
2. [System Architecture](#2-system-architecture)
3. [Two-Phase Document Pipeline (Python First → Smart OCR → LLM Linking)](#3-two-phase-document-pipeline-python-first--smart-ocr--llm-linking)
4. [Target Table Structure (Exact NMIMS Layout)](#4-target-table-structure-exact-nmims-layout)
5. [In-Website Data Entry, Auto-Save & Resume Architecture](#5-in-website-data-entry-auto-save--resume-architecture)
6. [On-Demand Export Engine (Anytime — Raw Marks Sheet)](#6-on-demand-export-engine-anytime)
7. [Phase 3: Automated CO Attainment Aggregation & Dual Export Pipeline (Excel + PDF)](#7-phase-3-automated-co-attainment-aggregation--dual-export-pipeline-excel--pdf)
8. [Recommended Tech Stack & Concurrency (20 Parallel Users)](#8-recommended-tech-stack--concurrency-20-parallel-users)
9. [Complete Database Schema (PostgreSQL DDL)](#9-complete-database-schema-postgresql-ddl)
10. [REST API Endpoint Specifications](#10-rest-api-endpoint-specifications)
11. [UI/UX Specifications](#11-uiux-specifications)
12. [Edge Cases, Security & Cost Optimization](#12-edge-cases-security--cost-optimization)
13. [Deployment Plan & Operational Readiness](#13-deployment-plan--operational-readiness)
14. [Production Scalability & Concurrency (30+ Parallel Users)](#14-production-scalability--concurrency-30-parallel-users)

---

## 1. Project Overview & Core Goal

The **CO-PO Marks Entry Sheet Generator & Web Workspace** is a full-stack web application tailored for university faculty to automate the creation, completion, and export of **Course Outcome–Program Outcome (CO-PO) marks entry sheets** matching the exact **SVKM's NMIMS** institutional layout.

### Core Capabilities

- **Multi-Format Academic Document Ingestion:** Faculty upload digital PDFs, scanned PDFs, Word documents (`.docx`), and Excel/CSV spreadsheets (`.xlsx`, `.csv`).
- **Deterministic + AI-Assisted Extraction:** The platform automatically extracts institute/course banner metadata, student rosters, Course Outcomes (COs), and question-to-CO mappings to assemble a fixed-structure, Excel-like marks entry grid.
- **Marks-Only Manual Entry:** Faculty enter **only** the marks attained by each student inside the web workspace. All structural and identity fields (`Sr. No.`, `Roll No.`, `Sap No.`, `Name of Student`, `Question`, `Part`, `CO`, `Total Marks`, and the top institute banner) are auto-populated and locked against accidental edits.
- **Continuous Draft Auto-Save & Resume:** Cell edits are debounced and persisted immediately to PostgreSQL via atomic `UPSERT` operations. Faculty can close the browser at any time and resume from their exact progress state.
- **Exact-Format Anytime Export:** Faculty can export the current sheet (draft or completed) at any time as:
  - A pre-styled `.xlsx` workbook matching the NMIMS template pixel-for-pixel.
  - A landscape `.pdf` rendered at `A3 landscape` (or `A4 landscape`) so wide question grids (20+ columns) never clip or wrap awkwardly.
- **Non-Blocking Concurrency:** Designed to comfortably support **~20 parallel concurrent users** without HTTP timeouts or worker starvation during CPU-bound parsing, OCR fallback, or external LLM calls.

---

## 2. System Architecture

### High-Level Component Diagram

```mermaid
flowchart LR
    subgraph Client["Client Browser (Next.js + AG Grid)"]
        UI["Marks Grid & Upload Workspace"]
        SS["Save Status & Debounce Queue"]
        EX["Export Download Trigger"]
    end

    subgraph API["API Tier (FastAPI Async)"]
        AUTH["JWT Auth & RBAC Middleware"]
        REST["REST Endpoints (202 / PATCH / GET)"]
        SSE["SSE Job Status Stream"]
    end

    subgraph Async["Background Worker Tier"]
        REDIS["Redis Broker & Cache"]
        WORKER["ARQ / Celery Workers"]
        PIPE["Python Extraction + Quality Gate"]
        OCR["OCR Fallback (PaddleOCR / Vision LLM)"]
        LLM["Structured Output LLM (JSON Schema)"]
    end

    subgraph Data["Persistence & Storage"]
        PG["PostgreSQL (Relational + JSONB)"]
        S3["S3-Compatible Storage (R2 / S3 / MinIO)"]
        TMPL["NMIMS .xlsx / HTML-CSS Templates"]
    end

    UI --> AUTH --> REST
    REST -->|"Presigned / Stream Upload"| S3
    REST -->|"Enqueue Job (202 Accepted)"| REDIS
    REST -->|"Read / Atomic UPSERT"| PG
    REST -->|"Poll / Stream"| SSE
    SSE --> REDIS

    REDIS --> WORKER
    WORKER -->|"Fetch Raw File"| S3
    WORKER --> PIPE
    PIPE -->|"Failed Pages Only"| OCR
    PIPE -->|"Clean Text"| LLM
    OCR -->|"OCR Markdown/Text"| LLM
    LLM -->|"Persist Structured JSON & Audit Text"| PG
    WORKER -->|"Publish Status"| REDIS

    EX --> REST
    REST --> TMPL
    REST -->|"Generate .xlsx / .pdf"| S3
```

### Request/Processing Lifecycle (Non-Blocking Upload)

```mermaid
sequenceDiagram
    actor Faculty
    participant Web as Next.js Frontend
    participant API as FastAPI Backend
    participant S3 as Object Storage
    participant Q as Redis Queue
    participant W as Python Worker
    participant AI as Vision / LLM API
    participant DB as PostgreSQL

    Faculty->>Web: Upload Question Paper (.pdf/.docx)
    Web->>API: POST /api/subjects/{id}/exams/upload
    API->>API: Validate MIME, size, auth & subject ownership
    API->>S3: Store immutable source file
    API->>DB: INSERT processing_jobs (status='queued')
    API->>Q: Enqueue process_question_paper(job_id)
    API-->>Web: 202 Accepted { job_id, status: "queued" }

    loop Until completed or failed (or via SSE)
        Web->>API: GET /api/jobs/{job_id}
        API-->>Web: { status, stage, extraction_method }
    end

    W->>S3: Download source file
    W->>W: Run PyMuPDF / pdfplumber / python-docx
    W->>W: Run Per-Page Quality Gate
    alt Any page fails quality gate
        W->>AI: Send ONLY failed page images to OCR / Vision LLM
        AI-->>W: Extracted text + tables
    end
    W->>DB: Fetch stored course_outcomes JSON
    W->>AI: CO-Linking prompt + strict JSON Schema
    AI-->>W: Structured questions & CO mapping
    W->>DB: Save exam (status='pending_verification'), exam_questions, raw_extracted_text
    W->>DB: UPDATE processing_jobs (status='completed')

    Web->>API: GET /api/exams/{exam_id}/verification
    API-->>Web: Editable Question/Part/CO/MaxMarks preview
    Faculty->>Web: Verify & confirm mappings
    Web->>API: PUT /api/exams/{exam_id}/verification
    API->>DB: Update exam_questions & set status='draft'
    Web-->>Faculty: Unlock Marks Entry Grid
```

---

## 3. Two-Phase Document Pipeline (Python First → Smart OCR → LLM Linking)

Separating **Course Setup** (once per semester) from **Exam Processing** (once per exam) eliminates redundant OCR/LLM processing, lowers API cost by 60–80%, and guarantees consistent Course Outcomes and student rosters across every assessment in a subject.

```
┌────────────────────────────────────────────────────────────────────────────┐
│ PHASE 1: COURSE SETUP (Once per Subject / Semester)                        │
│                                                                            │
│  Student List (.xlsx/.csv) ──► pandas/openpyxl (Deterministic) ──► DB      │
│                                                                            │
│  Course Policy (.pdf/.docx) ──► Python Parser ──► Per-Page Quality Gate    │
│                                                     │          │           │
│                                                   PASS        FAIL         │
│                                                     │          ▼           │
│                                                     │   OCR / Vision LLM   │
│                                                     ▼          │           │
│                                              Merged Clean Text ◄┘          │
│                                                     │                      │
│                                                     ▼                      │
│                                       LLM Structured Output (JSON Schema)  │
│                                                     │                      │
│                                                     ▼                      │
│                                   subjects + course_outcomes (PostgreSQL)  │
└────────────────────────────────────────────────────────────────────────────┘
                                       │
                                       │ Reused for every exam
                                       ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ PHASE 2: EXAM PROCESSING (Per Assessment / Exam)                           │
│                                                                            │
│  Question Paper (.pdf/.docx) ─► Python Parser ─► Per-Page Quality Gate     │
│                                                     │          │           │
│                                                   PASS        FAIL         │
│                                                     │          ▼           │
│                                                     │   OCR / Vision LLM   │
│                                                     ▼          │           │
│  Stored COs JSON (from DB) ────────────────► Merged Clean Text ◄┘          │
│                                    │                                       │
│                                    ▼                                       │
│                     LLM CO-Linking (Strict JSON Schema)                    │
│                                    │                                       │
│                                    ▼                                       │
│            Human-in-the-Loop Verification Gate (Mandatory UI)              │
│                                    │                                       │
│                                    ▼                                       │
│             Unlocked NMIMS Marks Entry Grid (Draft / Auto-Save)            │
└────────────────────────────────────────────────────────────────────────────┘
```

### 3.1 Phase 1: Course Setup (Uploaded Once at Start of Semester)

#### Step 1.1: Student List Upload (`.xlsx` / `.csv`)
- **Zero AI / Zero OCR:** Parsed deterministically using `pandas` and `openpyxl` (or `csv` sniffer for delimiters).
- **Target Fields:**
  - `sr_no` (integer, auto-sequenced `1..N` if missing)
  - `roll_no` (string, e.g., `A001`, `R-12`)
  - `sap_no` (string — preserved as text to prevent scientific notation or leading-zero stripping)
  - `full_name` (`Name of Student`)
- **Header Normalization Engine:** Strips whitespace, lowercases, removes punctuation, and maps column aliases using a deterministic dictionary followed by optional fuzzy matching (`rapidfuzz` score ≥ 85):

| Canonical Field | Accepted Column Header Aliases |
| :--- | :--- |
| `sr_no` | `sr no`, `sr. no.`, `s.no`, `serial no`, `serial number`, `#` |
| `roll_no` | `roll no`, `roll no.`, `roll number`, `roll_id`, `roll` |
| `sap_no` | `sap no`, `sap no.`, `sap id`, `sapid`, `sap`, `student id`, `enrollment no`, `prn` |
| `full_name` | `name of student`, `student name`, `name`, `full name`, `candidate name` |

- **Header Row Detection:** Scans the first 15 rows to locate the true header row (bypassing institutional title banners above the student roster).
- **Validation Rules:**
  - Reject duplicate `sap_no` values within the same subject roster (returning exact row numbers).
  - Drop trailing blank rows and summary footer rows (e.g., `"Total Students: 65"`).
  - Strip extra whitespace from student names while preserving casing (or applying title-case preview).

#### Step 1.2: Course Policy Upload (`.pdf` / `.docx` / Scanned PDF)

Runs through the **Cost-Saving Extraction Pipeline**:

1. **Deterministic Python Extraction (First Pass):**
   - **`.docx`:** Uses `python-docx` to extract ordered body paragraphs, header/footer context (first page only), and full table grids (e.g., CO-PO articulation matrices) converted into pipe-delimited Markdown tables.
   - **Digital `.pdf`:** Uses `PyMuPDF` (`fitz`) for fast layout-aware text extraction (`get_text("blocks")` / reading order) and `pdfplumber` for structured table detection (preserving row/column alignment for CO-PO tables and marking schemes).

2. **Per-Page Quality Gate:**
   Each PDF page is independently scored before deciding whether OCR is required. A page **fails** the gate and is routed to OCR Fallback if **any** of the following triggers:

   | Gate Metric | Threshold / Condition | Failure Interpretation |
   | :--- | :--- | :--- |
   | **Character Count** | `< 100` non-whitespace chars on a content page | Image-only scan or vector-outlined text |
   | **Replacement / Corrupt Glyph Ratio** | `> 2%` of chars are `\uFFFD` (``), `(cid:X)`, or control chars | Broken font encoding / CMap table |
   | **Image Coverage Ratio** | Embedded raster images cover `> 60%` of page area while text chars `< 300` | Scanned document wrapped inside PDF |
   | **Whitespace / Token Anomaly** | Average word length `< 2` chars or `> 25` chars across page | Broken kerning or concatenated text blocks |
   | **Table Integrity Failure** | Detected table bounding box contains merged garbage or empty cell ratio `> 85%` | Flattened or image-embedded matrix |

3. **Smart OCR Fallback (Failed Pages Only):**
   - Only pages flagged `FAIL` are rendered at **200–300 DPI PNG** via `PyMuPDF`.
   - **Option A — Vision LLM (Recommended Default):** Send failed page images directly to a fast, low-cost multimodal Vision LLM (e.g., Gemini Flash) with instructions to transcribe exact text and reconstruct tables in Markdown. Delivers higher accuracy on multi-column academic scans and nested CO tables with zero GPU infrastructure overhead.
   - **Option B — Self-Hosted PaddleOCR:** Available for strict data-residency deployments; runs layout analysis + table structure recognition (PP-Structure) on CPU/GPU workers.
   - Reassemble the document in original page order, tagging each page with its `extraction_method` (`python_docx`, `pymupdf_pdfplumber`, `vision_llm`, or `paddleocr`).

4. **LLM Structured Output Extraction (Course Policy JSON Schema):**
   Send the cleaned Course Policy text to the LLM with **Strict Structured Outputs** conforming to the following JSON Schema:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "CoursePolicyExtraction",
  "type": "object",
  "required": ["banner_metadata", "course_outcomes"],
  "additionalProperties": false,
  "properties": {
    "banner_metadata": {
      "type": "object",
      "required": [
        "institute_name",
        "school_name",
        "programme",
        "branch",
        "year",
        "semester",
        "academic_year",
        "subject_name",
        "faculty_name"
      ],
      "additionalProperties": false,
      "properties": {
        "institute_name": { "type": "string", "description": "e.g., SVKM's NMIMS" },
        "school_name": { "type": "string", "description": "e.g., Mukesh Patel School of Technology Management & Engineering" },
        "programme": { "type": "string", "description": "e.g., B.Tech." },
        "branch": { "type": "string", "description": "e.g., Computer Engineering" },
        "year": { "type": "string", "description": "e.g., Third Year" },
        "semester": { "type": "string", "description": "e.g., Semester V" },
        "academic_year": { "type": "string", "description": "e.g., 2026-27" },
        "subject_name": { "type": "string", "description": "Course title and optional course code" },
        "faculty_name": { "type": "string", "description": "Primary faculty name" }
      }
    },
    "course_outcomes": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": ["co_number", "co_code", "description"],
        "additionalProperties": false,
        "properties": {
          "co_number": { "type": "integer", "minimum": 1, "maximum": 12 },
          "co_code": { "type": "string", "pattern": "^CO[0-9]+$" },
          "description": { "type": "string" },
          "blooms_level": {
            "type": ["string", "null"],
            "enum": ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create", null]
          }
        }
      }
    }
  }
}
```

- **Persistence:** Stored in `subjects` (banner fields + `metadata_json` + `raw_policy_text`) and `course_outcomes` (normalized rows linked to `subject_id`). Reused for every exam under that subject.

---

### 3.2 Phase 2: Exam Processing (Uploaded Whenever an Exam is Conducted)

#### Step 2.1: Question Paper Upload (`.pdf` / `.docx` / Scanned PDF)
- Uses the exact same **Python First → Per-Page Quality Gate → OCR Fallback** pipeline described in Section 3.1.
- Special preprocessing for exam papers:
  - Strips repeated running headers/footers across pages (e.g., page numbers, `"Turn Over"`, `"P.T.O."`, university watermark text).
  - Preserves hierarchical numbering (`Q.1`, `1.`, `a)`, `(i)`, `Q6 (bi)`, `OR` blocks) and right-aligned mark columns (`[5]`, `(4 Marks)`, `2+2`).

#### Step 2.2: LLM CO-Linking Step
- Fetch the persisted `course_outcomes` array from PostgreSQL for the selected `subject_id`.
- Construct a prompt pairing `[Stored Course Policy / COs JSON]` + `[Extracted Question Paper Text]`.
- Enforce **strict JSON Schema Structured Output** constraining `co` values to valid `co_number` integers present in that subject's `course_outcomes` table.
- **Explicit Mapping Precedence:**
  1. If the question paper explicitly prints a CO tag (e.g., `[CO2]`, `CO-1`), extract it directly.
  2. If CO tags are missing or partially omitted, infer the best-matching `co_number` from the stored `course_outcomes` descriptions and flag `co_source: "inferred"` in the extraction snapshot for faculty scrutiny.

**Target Output JSON Payload:**

```json
{
  "assessment_name": "Term End Exam",
  "total_paper_marks": 100,
  "questions": [
    { "question": "Q.1", "part": "(a)", "co": 1, "max_marks": 5 },
    { "question": "Q.1", "part": "(b)", "co": 1, "max_marks": 5 },
    { "question": "Q.1", "part": "(c)", "co": 2, "max_marks": 5 },
    { "question": "Q6",  "part": "(bi)", "co": 2, "max_marks": 4 },
    { "question": "Q6",  "part": "(bii)", "co": 2, "max_marks": 4 },
    { "question": "Q6",  "part": "(biii)", "co": 2, "max_marks": 2 }
  ]
}
```

#### Step 2.3: Human-in-the-Loop Verification Gate (Mandatory)
- Every newly processed exam lands in `status = 'pending_verification'`. **The student marks entry grid remains locked** until faculty explicitly verify and confirm the mapping.
- The Verification UI renders a compact, inline-editable preview table displaying the 4 extracted header rows (`Question`, `Part`, `CO`, `Total Marks`) alongside a read-only panel showing the `raw_extracted_text` / source PDF viewer.
- Faculty can:
  - Edit `question` labels (e.g., `Q.1`, `Q6`), `part` labels (e.g., `(a)`, `(bi)`), `co` dropdown (restricted to valid subject COs), and `max_marks` (numeric).
  - Add missing sub-parts, delete hallucinated rows, or reorder columns via drag-and-drop.
  - Edit `assessment_name` and `total_paper_marks` (e.g., `100`).
  - See a live **Sum Check Badge** comparing `sum(question max_marks)` against `total_paper_marks` (warning in amber if optional questions cause `sum > total_paper_marks`, error if `sum < total_paper_marks`).
- Clicking **"Confirm & Unlock Marks Sheet"** commits the verified columns to `exam_questions` and transitions the exam to `status = 'draft'`.

---

## 4. Target Table Structure (Exact NMIMS Layout)

Both the interactive web grid and the `.xlsx` / `.pdf` exports must faithfully replicate the fixed **SVKM's NMIMS CO-PO Marks Entry Sheet** structure.

### Visual Layout Blueprint

```
+=================================================================================================================================+
|                                    SVKM's NMIMS (Merged Top Banner Rows)                                                        |
|                    Mukesh Patel School of Technology Management & Engineering (School Name)                                     |
|  Programme: B.Tech.    | Branch: Computer Engineering | Year: Third Year | Semester: V | Academic Year: 2026-27                |
|  Assessment Type: Term End Exam                        | Subject: Database Management Systems | Faculty: Dr. A. Sharma         |
+---------+----------+-----------+--------------------+-------+---------+---------+---------+---------+---------+---------+--------+
| Sr. No. | Roll No. | Sap No.   | Name of Student    | Max   |   Q.1   |   Q.1   |   Q.1   |   Q6    |   Q6    |   Q6    |Question| ← Yellow (Frozen)
|         |          |           |                    | Marks |   (a)   |   (b)   |   (c)   |  (bi)   |  (bii)  | (biii)  |  Part  | ← Yellow (Frozen)
|         |          |           |                    |       |    1    |    1    |    2    |    2    |    2    |    2    |   CO   | ← Yellow (Frozen)
|         |          |           |                    |  100  |    5    |    5    |    5    |    4    |    4    |    2    |Total Mk| ← Yellow (Frozen)
+---------+----------+-----------+--------------------+-------+---------+---------+---------+---------+---------+---------+--------+
|    1    |   A001   | 700123001 | Aarav Patel        |  100  |   4.5   |    5    |   3.5   |    4    |    2    |    0    |        | ← Editable Cells
|    2    |   A002   | 700123002 | Diya Nair          |  100  |         |         |         |         |         |         |        | ← Blank by default
|    3    |   A003   | 700123003 | Rohan Kulkarni     |  100  |   3.0   |   4.25  |    5    |    3    |    4    |    2    |        |
+---------+----------+-----------+--------------------+-------+---------+---------+---------+---------+---------+---------+--------+
  ◄─────────────── Frozen Left Columns ──────────────►         ◄─────────────── Horizontally Scrollable Questions ──────────────►
```

### Detailed Structural Specification

| Section | Row/Column Behavior | Fields & Styling |
| :--- | :--- | :--- |
| **Top Banner Rows (Merged Headers)** | Fixed above grid (rendered as semantic header block in web UI; merged spreadsheet rows in `.xlsx`/`.pdf`). | Institute Name, School Name, Programme, Branch, Year, Semester, Academic Year, Assessment Type, Subject, Name of the Faculty. |
| **Fixed Left Columns (Frozen / Pinned)** | `pinned: 'left'`, read-only, light neutral background. | `Sr. No.`, `Roll No.`, `Sap No.`, `Name of Student`, `Total/Max Paper Marks` (e.g., `100`). |
| **Dynamic Header Rows (4 Stacked Rows, Frozen)** | Sticky top header group, **highlighted yellow (`#FFF200` / `#FEF08A`)**, bold black centered text, thin `#000000` grid borders. | **Row 1:** `Question` (`Q.1`, `Q.2`, `Q3`, `Q6`, `Q7`, …)<br>**Row 2:** `Part` (`(a)`, `(b)`, `(c)`, `(bi)`, `(bii)`, `(biii)`, …)<br>**Row 3:** `CO` (`1`, `2`, `3`, …)<br>**Row 4:** `Total Marks` (`5`, `10`, `4`, `2`, …) |
| **Editable Data Cells** | White background, editable on click/keypress, numeric cell editor. | Blank (`null`) by default (distinguishing unentered from `0`). Accepts integers, decimals (e.g., `3.5`, `4.25`), and `0`. |

### Real-Time Cell Validation Rules

- **Accepted Values:** `null` / empty string (ungraded/absent), `0`, positive integers, and decimals up to 2 decimal places (e.g., `0.5`, `3.5`, `4.25`).
- **Blocked / Flagged Values:**
  - Any value `< 0` → Rejected immediately with inline red border and tooltip: `"Marks cannot be negative."`
  - Any value `> max_marks` for that specific question part → Rejected immediately with inline red border and tooltip: `"Exceeds max marks (e.g., 5) for Q.1 (a)."`
  - Non-numeric characters → Rejected on input.
- **No Unsaved Invalid Writes:** Invalid cell values stay flagged locally in the grid and are **never** dispatched to the `PATCH` auto-save endpoint.

---

## 5. In-Website Data Entry, Auto-Save & Resume Architecture

### 5.1 Frontend Grid Implementation
- **Recommended Grid Library:** **AG Grid Community** (primary choice for virtualized scrolling, native `pinned: 'left'`, multi-row custom header groups, and zero licensing cost) — alternative compatible option: **Handsontable** or **TanStack Table v8**.
- **Excel-Like Keyboard Navigation:**
  - `Enter` / `Shift+Enter`: Commit cell edit and move focus **down** / **up** within the same question column.
  - `Tab` / `Shift+Tab`: Commit cell edit and move focus **right** / **left** across question columns (wrapping to the next row at the end).
  - Arrow keys (`↑`, `↓`, `←`, `→`): Navigate adjacent cells when not in edit mode.
  - Typing a digit directly on a focused cell starts edit mode immediately.
- **Frozen Layout:** Both the 5 left identity columns and the 4 yellow stacked header rows remain fixed during horizontal and vertical scrolling.
- **Visual Auto-Save Status Badge (Top Toolbar):**
  - `Saved at HH:MM` (green check icon) — all pending edits confirmed by server.
  - `Saving...` (subtle spinner) — debounced `PATCH` request in flight.
  - `Unsaved changes (N)` (amber dot) — edits queued in debounce window.
  - `Offline / Retrying...` (red warning) — network error; edits held safely in memory + `localStorage` fallback queue and retried with exponential backoff.

### 5.2 Save Anytime & Resume Workflow

```mermaid
stateDiagram-v2
    [*] --> Idle: Load Grid Payload
    Idle --> Dirty: User edits valid cell
    Dirty --> Dirty: Additional edits within 600ms debounce window
    Dirty --> Saving: 600ms idle OR 10 cells queued OR blur/tab hide
    Saving --> Saved: HTTP 200 OK (atomic UPSERT)
    Saving --> RetryQueue: Network / 5xx error
    RetryQueue --> Saving: Exponential backoff (1s, 2s, 4s, 8s)
    Saved --> Dirty: Next edit
    Saved --> [*]: Browser closed / navigated away
```

- **Delta-Only Batch `PATCH`:**
  - Client maintains a `Map<"${studentId}:${questionId}", marksObtained | null>` of dirty cells.
  - On debounce flush (every `600ms` of inactivity, when batch size reaches `10` cells, or immediately on `visibilitychange` / `beforeunload`), send only the modified cells to `PATCH /api/exams/{exam_id}/marks`.
- **Atomic Database Persistence:**
  - Backend executes a single parameterized PostgreSQL `INSERT ... ON CONFLICT (exam_id, student_id, question_id) DO UPDATE SET marks_obtained = EXCLUDED.marks_obtained, updated_at = NOW()`.
  - Simultaneously updates `exams.last_edited_at = NOW()` inside the same transaction.
  - Clearing a cell back to blank sends `marks_obtained: null` (stored as `NULL` rather than `0`).
- **Resume Dashboard:**
  - Each exam card displays exact completion progress computed from PostgreSQL:
    - Example: **`Resume Draft — 42/65 students entered`**
    - Badge: `draft` (amber) | `completed` (green) | `pending_verification` (blue)
    - Timestamp: `Last edited: 24 Dec 2026, 14:32`
  - **Definition of "Student Entered":** A student with at least one non-null `marks_obtained` cell in that exam.
  - Clicking **"Mark as Completed"** sets `exams.status = 'completed'` (still exportable and reopenable by the owning faculty member if corrections are needed).

---

## 6. On-Demand Export Engine (Anytime)

Faculty can trigger `.xlsx` or `.pdf` exports at any point — whether the exam is a partial draft or completed. Exports always read the latest committed state directly from PostgreSQL (never trusting stale client-side caches).

### 6.1 Excel Export (`.xlsx`)
- **Library:** `openpyxl`
- **Template-Driven Generation:**
  1. Load a pre-styled, version-controlled NMIMS blank template (`templates/nmims_co_po_template.xlsx`) containing exact institutional fonts (`Calibri` / `Times New Roman`), border weights, print margins, page setup (landscape, fit-to-1-page-wide), and merged top banner styles.
  2. Inject top banner metadata (`institute_name`, `school_name`, `programme`, `branch`, `year`, `semester`, `academic_year`, `assessment_name`, `subject_name`, `faculty_name`) into the designated template cells.
  3. Dynamically expand columns starting at column `F` for every ordered row in `exam_questions`:
     - Row 1 of header block: `question_label` (e.g., `Q.1`)
     - Row 2 of header block: `part_label` (e.g., `(a)`)
     - Row 3 of header block: `co_number` (e.g., `1`)
     - Row 4 of header block: `max_marks` (e.g., `5`)
     - Apply yellow solid fill (`PatternFill(fill_type='solid', fgColor='FFF200')`), bold font, centered alignment, and thin black borders across all 4 stacked rows.
  4. Dynamically merge top banner rows horizontally across the final question column width so the banner always spans edge-to-edge.
  5. Populate student rows (`Sr. No.`, `Roll No.`, `Sap No.` formatted explicitly as text `@`, `Name of Student`, `total_paper_marks`) and inject saved `marks_obtained` values (leaving `NULL` cells blank).
  6. Stream bytes directly via FastAPI `StreamingResponse` with `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` and sanitized `Content-Disposition: attachment; filename="<subject>_<assessment>_marks.xlsx"`.

### 6.2 PDF Export (`.pdf`)
- **Library:** `WeasyPrint` (HTML5 + CSS3 → PDF)
- **Layout & Pagination Strategy:**
  - Render a Jinja2 HTML template reproducing the exact NMIMS banner, yellow 4-row header, and bordered student grid.
  - Configure paged media CSS for wide tables:
    ```css
    @page {
      size: A3 landscape;
      margin: 8mm 6mm 10mm 6mm;
      @bottom-right {
        content: "Page " counter(page) " of " counter(pages);
        font-size: 7pt;
      }
    }
    ```
  - Automatically fall back to `A4 landscape` when `question_count <= 14` (configurable via optional `?paper_size=a3|a4` query param).
  - Use `thead { display: table-header-group; }` so the 4 yellow stacked header rows automatically repeat at the top of every continuation page for large classes (60–120+ students).
  - Use `tr { break-inside: avoid; page-break-inside: avoid; }` so no student row splits across pages.
  - Set `table-layout: fixed` with compact cell padding so 20–35 question columns remain crisp and readable without text clipping or awkward line wraps.

---

## 7. Phase 3: Automated CO Attainment Aggregation & Dual Export Pipeline (Excel + PDF)

Once faculty finish entering question-wise marks (or save a partial draft) in the web workspace, **Phase 3** automatically computes per-student **Course Outcome (CO) attainment** across `CO1`–`CO6` (or dynamically for however many COs are defined in the subject's Course Policy). Faculty can preview the calculated attainment table live in the browser and download a pixel-accurate **SVKM's NMIMS CO Attainment Summary Sheet** in either **Excel (`.xlsx` with live formulas)** or **PDF (`.pdf` landscape)**.

### 7.1 Phase 3 End-to-End Pipeline Diagram

```mermaid
flowchart LR
    DB[("Saved Marks DB\n(PostgreSQL:\nstudent_marks + exam_questions\n+ course_outcomes)")]
    AGG["CO Aggregator Service\ncompute_co_attainment(exam_id)\n(Exact Decimal Math + Div/0 Guard)"]

    subgraph Outputs["Delivery Channels"]
        WEB["Live Web Preview\n(GET /api/exams/{id}/co-summary)"]
        XLSX["Dual-Tab Excel Engine\n(openpyxl in threadpool)\nTab 1: Raw_Marks\nTab 2: CO_Attainment (Live Formulas)"]
        PDF["Landscape PDF Engine\n(Jinja2 + WeasyPrint in threadpool)\nA4 / A3 Auto-Fit"]
    end

    DL["Browser Download\n(Pure io.BytesIO Stream)"]

    DB --> AGG
    AGG -->|"JSON Payload"| WEB
    AGG -->|"In-Memory Bytes"| XLSX --> DL
    AGG -->|"In-Memory Bytes"| PDF --> DL
```

### 7.2 Target CO Attainment Summary Sheet Layout (Exact NMIMS Format)

```
+=================================================================================================================================================+
|                                                     SVKM's NMIMS (Merged Top Banner Rows 1-6)                                                   |
|                                   Mukesh Patel School of Technology Management & Engineering                                                    |
|  Programme: B.Tech.   | Branch: Computer Engineering | Year: Third Year | Semester: V | Academic Year: 2026-27                                  |
|  Internal Continuous Assessment : TEE                | Subject: Database Management Systems | Name of the Faculty: Dr. A. Sharma               |
+-----+-------+-----------+-----------------+---------+---------+---------+---------+---------+---------+---------+------+------+------+------+------+------+
| Sr. | Roll  | Sap No.   | Name of Student |   CO1   |   CO1   |   CO2   |   CO2   |   CO3   |   CO3   |  ...    |       % CO ACHIEVED (Light Blue)   |
| No. | No.   |           |                 |Achieved |Weightage|Achieved |Weightage|Achieved |Weightage|CO4..CO6 | CO 1 | CO 2 | CO 3 | CO 4 | CO 5 | CO 6 |
+-----+-------+-----------+-----------------+---------+---------+---------+---------+---------+---------+---------+------+------+------+------+------+------+
|  1  | A001  | 700123001 | Aarav Patel     |  14.00  |  30.00  |  19.00  |  20.00  |  28.50  |  50.00  |  0 / 0  |46.67 |95.00 |57.00 | 0.00 | 0.00 | 0.00 |
|  2  | A002  | 700123002 | Diya Nair       |  22.50  |  30.00  |  16.00  |  20.00  |  30.75  |  50.00  |  0 / 0  |75.00 |80.00 |61.50 | 0.00 | 0.00 | 0.00 |
+-----+-------+-----------+-----------------+---------+---------+---------+---------+---------+---------+---------+------+------+------+------+------+------+
  ◄──────── Fixed Left Columns ───────────►   ◄────────── Middle CO Breakdown (Paired per CO) ──────────►   ◄── Shaded #DCE6F1 / #D9E1F2 (Bold) ──►
```

- **Top Banner Rows (Merged Rows 1–6):** Institute Name (`SVKM's NMIMS`), School Name, `Programme`, `Branch`, `Year`, `Semester`, `Academic Year`, `Internal Continuous Assessment : TEE` (or exam's `assessment_name`), `Subject`, `Name of the Faculty`.
- **Fixed Left Columns:** `Sr. No.`, `Roll No.`, `Sap No.`, `Name of Student`.
- **Middle CO Breakdown Columns (Paired per CO):** `CO1 Achieved` | `CO1 Weightage`, `CO2 Achieved` | `CO2 Weightage`, …, dynamically repeated for every active CO (default `CO1`–`CO6`, scaling automatically for subjects with fewer or more COs such as `CO1`–`CO4` or `CO1`–`CO8`).
- **Right Summary Section (Shaded Light Blue Header `#DCE6F1` / `#D9E1F2` & Bold Values):**
  - Merged parent header: **`% CO ACHIEVED`**
  - Sub-columns: `CO 1`, `CO 2`, `CO 3`, `CO 4`, `CO 5`, `CO 6` (formatted to 2 decimal places, e.g., `46.67`, `95.00`, `0.00`).

### 7.3 Exact Aggregation Logic (`compute_co_attainment(exam_id)`)

A single deterministic backend service function `compute_co_attainment(exam_id)` aggregates saved `student_marks` joined with `exam_questions`, `students`, and `course_outcomes`:

- **Determine CO Range Dynamically:**
  - Read all distinct `co_number` values defined for the subject in `course_outcomes` (and union with any `co_number` present in `exam_questions`).
  - Default standard template displays `1..max(6, max_co_number)` when matching the 6-CO NMIMS sheet, or exact configured COs when specified via query/subject settings.
- **Exact Decimal Arithmetic:** All sums and percentages use Python's `decimal.Decimal` with `ROUND_HALF_UP` to 2 decimal places (`0.01`) to avoid binary floating-point artifacts on decimal marks (e.g., `28.5`, `30.75`, `13.5`).
- **Per Course Outcome `k` Calculation:**
  1. **`CO_k Weightage`:**
     $$\text{CO}_k\text{ Weightage} = \sum_{q \in \text{exam\_questions},\; q.\text{co} = k} q.\text{max\_marks}$$
     If no question in the exam maps to `CO_k` (e.g., `CO4`, `CO5`, `CO6`), set `CO_k Weightage = 0.00`.
  2. **`CO_k Achieved` (per student `s`):**
     $$\text{CO}_k\text{ Achieved}(s) = \sum_{q \in \text{exam\_questions},\; q.\text{co} = k} \text{COALESCE}(\text{marks\_obtained}(s, q),\, 0)$$
     - For **draft previews**, `NULL` (unentered) marks contribute `0` to the running sum so totals never break.
     - Optional/unattempted questions are treated as `0` in attainment calculation.
     - Each student row also carries a `has_entered_marks` boolean so the UI can distinguish an unentered student from one who scored `0.00`.
  3. **`% CO_k Achieved` (per student `s`):**
     $$\text{\% CO}_k \text{ Achieved} = \begin{cases} \text{round}\left(\dfrac{\text{CO}_k\text{ Achieved}}{\text{CO}_k\text{ Weightage}} \times 100,\ 2\right) & \text{if } \text{CO}_k\text{ Weightage} > 0 \\[8pt] 0.00 & \text{if } \text{CO}_k\text{ Weightage} = 0 \end{cases}$$
- **Division-by-Zero Guard:** Explicitly checks `CO_k Weightage == 0` so unused COs (`CO4`–`CO6`) cleanly output `0.00` instead of raising `ZeroDivisionError` in Python or producing `#DIV/0!` in Excel.

### 7.4 Dual-Sheet Excel Export Engine (`openpyxl`)

When faculty request `GET /api/exams/{exam_id}/export?format=xlsx&type=co_attainment`, FastAPI builds a **2-tab workbook** completely in memory (`io.BytesIO()`):

| Tab Name | Purpose & Contents |
| :--- | :--- |
| **`Raw_Marks`** | Original question-wise marks entry sheet (`Sr. No.`, `Roll No.`, `Sap No.`, `Name of Student`, `Max Marks`, dynamic question columns `Q.1 (a)`, `Q.1 (b)`, …, with the 4 stacked yellow header rows including `CO` row and `Total Marks` row). |
| **`CO_Attainment`** | Exact NMIMS CO Attainment Summary Sheet powered by **live cross-sheet Excel formulas** referencing `Raw_Marks`. |

**`CO_Attainment` Sheet Construction Rules:**

- **Merged Top Banner Rows (Rows 1–6):** Populated from `subjects` + `exams` metadata and merged dynamically from column `A` through the final `% CO ACHIEVED` column.
- **Stacked Header Block:**
  - `Sr. No.`, `Roll No.`, `Sap No.`, `Name of Student` (vertically merged across header rows).
  - Paired columns for each CO `k`: `CO{k} Achieved` | `CO{k} Weightage`.
  - Merged parent header **`% CO ACHIEVED`** shaded light blue (`PatternFill(fill_type='solid', fgColor='DCE6F1')`), with bold sub-headers `CO 1`, `CO 2`, …, `CO N`.
- **Live Excel Formulas (Per Student Row `r`, assuming `Raw_Marks` has question columns `F` to `last_col`, CO row = `10`, Max Marks row = `11`, student marks starting row `12`):**
  - **`CO{k} Achieved` cell:**
    ```excel
    =SUMIF(Raw_Marks!$F$10:$Z$10, 1, Raw_Marks!F12:Z12)
    ```
  - **`CO{k} Weightage` cell:**
    ```excel
    =SUMIF(Raw_Marks!$F$10:$Z$10, 1, Raw_Marks!$F$11:$Z$11)
    ```
  - **`% CO ACHIEVED` cell (example where `E12` = Achieved, `F12` = Weightage):**
    ```excel
    =IF(F12=0, 0, (E12/F12)*100)
    ```
    Number format: `0.00`, font: **Bold**.
  - Column indices (`F`, `Z`, etc.) are computed dynamically using `openpyxl.utils.get_column_letter()` so the formulas adapt to any number of questions and COs.
- **Institutional Styling & Print Setup:**
  - Thin `#000000` borders around every table cell.
  - Classic institutional font (`Times New Roman` or `Calibri`, `10pt` body / `10pt–12pt` bold headers).
  - Centered numeric cells, left/center aligned student names, light blue tint on the entire `% CO ACHIEVED` header and summary column group.
  - `Sap No.` explicitly formatted as text (`@`) to prevent scientific notation.
  - Page setup:
    - `ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE`
    - `ws.page_setup.paperSize = ws.PAPERSIZE_A4` (auto-upgrade to `ws.PAPERSIZE_A3` when `co_count > 6`)
    - `ws.sheet_properties.pageSetUpPr.fitToPage = True`
    - `ws.page_setup.fitToWidth = 1`
    - `ws.page_setup.fitToHeight = 0`
    - Repeat header rows on every printed page: `ws.print_title_rows = '1:11'`
- **In-Memory Streaming:** Write workbook to `io.BytesIO()`, rewind (`seek(0)`), and return via `StreamingResponse` with:
  - `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
  - `Content-Disposition: attachment; filename="{Subject}_{Assessment}_CO_Attainment.xlsx"` (filename sanitized).

### 7.5 Automated PDF Export Engine (`Jinja2` + `WeasyPrint`)

When faculty request `GET /api/exams/{exam_id}/export?format=pdf&type=co_attainment`, FastAPI renders the exact same payload from `compute_co_attainment(exam_id)` into a Jinja2 HTML/CSS template (`co_attainment_pdf.html`) and compiles it to PDF bytes in memory via `WeasyPrint`:

- **CSS Paged Media Configuration:**
  ```css
  @page {
    size: A4 landscape; /* Auto-switched to A3 landscape when co_count > 6 */
    margin: 8mm;
    @bottom-right {
      content: "Page " counter(page) " of " counter(pages);
      font-family: "Times New Roman", serif;
      font-size: 7.5pt;
    }
  }
  thead { display: table-header-group; }
  tr { break-inside: avoid; page-break-inside: avoid; }
  .pct-col { background-color: #DCE6F1; font-weight: bold; }
  ```
- **Visual Parity:** Merged institutional banner, crisp thin black grid borders, paired `COx Achieved` / `COx Weightage` columns, light blue `#DCE6F1` shaded `% CO ACHIEVED` block, and bold `0.00`-formatted percentage values.
- **In-Memory Streaming:** Generate PDF directly into bytes (`HTML(string=rendered_html).write_pdf()`) and return via `StreamingResponse` with `Content-Type: application/pdf` and `Content-Disposition: attachment; filename="{Subject}_{Assessment}_CO_Attainment.pdf"`.

### 7.6 Phase 3 Concurrency, Performance & Edge Cases

- **Non-Blocking Threadpool Execution (~20 Parallel Users):** Both `openpyxl` workbook generation and `WeasyPrint` HTML-to-PDF compilation are CPU-bound synchronous operations. Execute them inside FastAPI's threadpool (`await run_in_threadpool(...)` / `anyio.to_thread.run_sync(...)`) so async marks auto-save `PATCH` requests remain sub-`25ms` during concurrent exports.
- **Zero Disk I/O:** Use pure `io.BytesIO` buffers with no temporary files written to the container filesystem — eliminating cleanup failures and cross-request race conditions.
- **Variable CO Counts:** Templates and Excel formula builders dynamically loop over the subject's CO list (`CO1`–`CO4`, `CO1`–`CO6`, `CO1`–`CO8`, etc.), automatically adjusting merged banner column spans and switching PDF/Excel paper size from `A4 landscape` to `A3 landscape` when `co_count > 6`.
- **Precision Safety:** Python `Decimal` throughout aggregation prevents floating-point rounding drift (e.g., `28.5 + 30.75 = 59.25`, never `59.25000000000001`).
- **Zero `#DIV/0!` Errors:** Both Python (`if weightage == 0: Decimal("0.00")`) and Excel (`=IF(F12=0, 0, (E12/F12)*100)`) explicitly handle zero-weightage COs.

---

## 8. Recommended Tech Stack & Concurrency (20 Parallel Users)

### Stack Overview

| Layer | Technology | Role & Justification |
| :--- | :--- | :--- |
| **Frontend** | Next.js 14+ (App Router), TypeScript, Tailwind CSS | SSR shell, fast client routing, strict API typing. |
| **Data Grid** | AG Grid Community | Virtualized scrolling, pinned left columns, multi-row headers, Excel keyboard nav. |
| **Backend API** | FastAPI (Python 3.12, async/await, Uvicorn) | High-concurrency async REST endpoints, native Pydantic v2 validation, OpenAPI docs. |
| **Task Queue** | ARQ (or Celery) + Redis 7 | Non-blocking background execution for file parsing, OCR fallback, and LLM calls. |
| **Document Parsing** | `pandas`, `openpyxl`, `python-docx`, `PyMuPDF` (`fitz`), `pdfplumber` | Fast, deterministic Python-first extraction before any paid AI call. |
| **OCR & LLM** | Vision LLM (e.g., Gemini Flash) / optional PaddleOCR | Smart fallback strictly for failed pages; Structured Outputs (JSON Schema) for policy & CO linking. |
| **Export Engine** | `openpyxl` (`.xlsx`) + `WeasyPrint` (`.pdf`) | Exact template fidelity for Excel and crisp `A3`/`A4` landscape PDF pagination. |
| **Database** | PostgreSQL 16 (`asyncpg` + SQLAlchemy 2.0) | ACID transactions, atomic `UPSERT`, `JSONB` snapshots, indexed lookups. |
| **Object Storage** | Cloudflare R2 / AWS S3 / MinIO | Immutable storage for uploaded academic files and generated export artifacts. |

### Concurrency Model for ~20 Parallel Users

- **API Workers:** `2–4` Uvicorn workers behind Nginx/Caddy reverse proxy. Marks auto-save `PATCH` requests complete in `< 25ms`, easily handling hundreds of concurrent edits.
- **Background Queue:** File uploads return **`202 Accepted` in `< 200ms`**. Concurrency limits in ARQ/Celery (`max_jobs = 8`) prevent RAM spikes when multiple faculty upload large PDFs simultaneously while keeping CPU free for API traffic and exports.
- **Job Progress Delivery:** Primary: lightweight polling (`GET /api/jobs/{job_id}` every `2s` with automatic backoff). Optional upgrade: Server-Sent Events (`GET /api/jobs/{job_id}/stream`) backed by Redis Pub/Sub.
- **Connection Pooling:** SQLAlchemy async pool sized at `pool_size=10, max_overflow=10` (well within PostgreSQL's default `100` connections).

### Baseline Server Sizing (API-Based LLM/OCR Fallback)

| Resource | Minimum Production Spec | Recommended Comfort Spec |
| :--- | :--- | :--- |
| **CPU** | 2 vCPU | 4 vCPU |
| **RAM** | 4 GB | 8 GB |
| **Storage** | 40 GB SSD (OS + PG + Redis) | 80 GB NVMe SSD |
| **Object Storage** | External R2 / S3 (zero local disk bloat) | External R2 / S3 |
| **Notes** | Add GPU / +8 GB RAM **only** if self-hosting PaddleOCR instead of using a Vision LLM API. | Handles 20+ simultaneous uploads, exports, and continuous auto-save traffic comfortably. |

---

## 9. Complete Database Schema (PostgreSQL DDL)

```sql
-- Enable UUID generation
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Enum types for strict state management
CREATE TYPE user_role AS ENUM ('faculty', 'admin');
CREATE TYPE exam_status AS ENUM ('processing', 'pending_verification', 'draft', 'completed', 'failed');
CREATE TYPE job_file_type AS ENUM ('student_list', 'course_policy', 'question_paper');
CREATE TYPE job_status AS ENUM ('queued', 'running', 'completed', 'failed');

-- 1. Users (Faculty & Admins)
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
);

-- 2. Subjects (Course Metadata & NMIMS Banner Fields)
CREATE TABLE subjects (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id       UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    institute_name      VARCHAR(255) NOT NULL,
    school_name         VARCHAR(255),
    programme           VARCHAR(100) NOT NULL,
    branch              VARCHAR(150) NOT NULL,
    academic_year       VARCHAR(20) NOT NULL,        -- e.g., '2026-27'
    year_of_study       VARCHAR(50) NOT NULL,        -- e.g., 'Third Year'
    semester            VARCHAR(50) NOT NULL,        -- e.g., 'Semester V'
    subject_code        VARCHAR(50),
    subject_name        VARCHAR(255) NOT NULL,
    faculty_name        VARCHAR(255) NOT NULL,
    metadata_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    policy_file_key     TEXT,                        -- S3 object key
    raw_policy_text     TEXT,                        -- Audit snapshot
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_subjects_owner ON subjects(owner_user_id);
CREATE INDEX idx_subjects_academic_year ON subjects(academic_year, semester);

-- 3. Course Outcomes (Extracted from Course Policy & Reused per Exam)
CREATE TABLE course_outcomes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id      UUID NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    co_number       SMALLINT NOT NULL CHECK (co_number >= 1 AND co_number <= 12),
    co_code         VARCHAR(10) NOT NULL,            -- e.g., 'CO1'
    description     TEXT NOT NULL,
    blooms_level    VARCHAR(30),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (subject_id, co_number),
    UNIQUE (subject_id, co_code)
);

CREATE INDEX idx_course_outcomes_subject ON course_outcomes(subject_id);

-- 4. Students (Roster Linked to Subject)
CREATE TABLE students (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id      UUID NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    sr_no           INTEGER NOT NULL CHECK (sr_no >= 1),
    roll_no         VARCHAR(50) NOT NULL,
    sap_no          VARCHAR(50) NOT NULL,            -- Stored as text to preserve leading zeros
    full_name       VARCHAR(255) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (subject_id, sap_no),
    UNIQUE (subject_id, sr_no)
);

CREATE INDEX idx_students_subject_order ON students(subject_id, sr_no);

-- 5. Exams (One Row per Assessment Instance)
CREATE TABLE exams (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id              UUID NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    assessment_name         VARCHAR(150) NOT NULL,   -- e.g., 'Term End Exam'
    total_paper_marks       NUMERIC(6, 2) NOT NULL CHECK (total_paper_marks > 0),
    has_optional_questions  BOOLEAN NOT NULL DEFAULT FALSE,
    status                  exam_status NOT NULL DEFAULT 'processing',
    question_paper_key      TEXT,                    -- S3 object key
    raw_extracted_text      TEXT,                    -- Audit snapshot
    raw_ai_snapshot_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_edited_at          TIMESTAMPTZ,
    verified_at             TIMESTAMPTZ,
    completed_at            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_exams_subject_status ON exams(subject_id, status);
CREATE INDEX idx_exams_last_edited ON exams(last_edited_at DESC NULLS LAST);

-- 6. Exam Questions (Ordered Columns Driving the 4 Yellow Header Rows)
CREATE TABLE exam_questions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id             UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    question_label      VARCHAR(30) NOT NULL,        -- e.g., 'Q.1', 'Q6'
    part_label          VARCHAR(30) NOT NULL DEFAULT '', -- e.g., '(a)', '(bi)'
    co_number           SMALLINT NOT NULL CHECK (co_number >= 1 AND co_number <= 12),
    max_marks           NUMERIC(6, 2) NOT NULL CHECK (max_marks > 0),
    display_order       INTEGER NOT NULL CHECK (display_order >= 1),
    co_source           VARCHAR(20) NOT NULL DEFAULT 'explicit', -- 'explicit' | 'inferred' | 'manual'
    is_optional_group   VARCHAR(50),                 -- e.g., 'Q2_OR_GROUP'
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (exam_id, display_order)
);

CREATE INDEX idx_exam_questions_exam_order ON exam_questions(exam_id, display_order);

-- 7. Student Marks (Sparse Cell Storage with Atomic UPSERT Target)
CREATE TABLE student_marks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id         UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    student_id      UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    question_id     UUID NOT NULL REFERENCES exam_questions(id) ON DELETE CASCADE,
    marks_obtained  NUMERIC(6, 2) CHECK (marks_obtained IS NULL OR marks_obtained >= 0),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (exam_id, student_id, question_id)
);

CREATE INDEX idx_student_marks_exam ON student_marks(exam_id);
CREATE INDEX idx_student_marks_exam_student ON student_marks(exam_id, student_id);

-- 8. Processing Jobs (Async Upload Tracking & Extraction Telemetry)
CREATE TABLE processing_jobs (
    job_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject_id          UUID REFERENCES subjects(id) ON DELETE CASCADE,
    exam_id             UUID REFERENCES exams(id) ON DELETE CASCADE,
    file_type           job_file_type NOT NULL,
    original_filename   VARCHAR(255) NOT NULL,
    file_storage_key    TEXT NOT NULL,
    status              job_status NOT NULL DEFAULT 'queued',
    extraction_method   VARCHAR(100),                -- e.g., 'pymupdf_pdfplumber', 'hybrid_vision_llm', 'pandas'
    pages_total         INTEGER,
    pages_ocr_fallback  INTEGER DEFAULT 0,
    error_message       TEXT,
    metrics_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ
);

CREATE INDEX idx_processing_jobs_owner_status ON processing_jobs(owner_user_id, status);
CREATE INDEX idx_processing_jobs_exam ON processing_jobs(exam_id);
```

---

## 10. REST API Endpoint Specifications

All endpoints (except auth) require `Authorization: Bearer <jwt>` and enforce subject-level ownership (`subject.owner_user_id == current_user.id` or `role == 'admin'`).

### 9.1 Upload Student List (Phase 1)

- **Endpoint:** `POST /api/subjects/{subject_id}/students/upload`
- **Content-Type:** `multipart/form-data`
- **Request Fields:** `file` (`.xlsx` or `.csv`, max `10 MB`)
- **Response (`202 Accepted`):**
```json
{
  "job_id": "8f2c1b0e-9a4d-4d6e-8c1f-2a7e5c9b0d11",
  "file_type": "student_list",
  "status": "queued",
  "status_url": "/api/jobs/8f2c1b0e-9a4d-4d6e-8c1f-2a7e5c9b0d11"
}
```

### 9.2 Upload Course Policy (Phase 1)

- **Endpoint:** `POST /api/subjects/{subject_id}/course-policy/upload`
- **Content-Type:** `multipart/form-data`
- **Request Fields:** `file` (`.pdf` or `.docx`, max `25 MB`)
- **Response (`202 Accepted`):**
```json
{
  "job_id": "c4e9b2f1-5d1a-4b88-9023-11a7e4f8d209",
  "file_type": "course_policy",
  "status": "queued",
  "status_url": "/api/jobs/c4e9b2f1-5d1a-4b88-9023-11a7e4f8d209"
}
```

### 9.3 Upload Question Paper (Phase 2)

- **Endpoint:** `POST /api/subjects/{subject_id}/exams/upload`
- **Content-Type:** `multipart/form-data`
- **Request Fields:**
  - `file` (`.pdf` or `.docx`, max `25 MB`)
  - `assessment_name` (optional string hint)
- **Response (`202 Accepted`):**
```json
{
  "job_id": "3a71e80b-1e2f-4e95-b761-99d04a1c5320",
  "exam_id": "7d1a4c92-0b6e-4c11-a219-55b3f8c21e04",
  "file_type": "question_paper",
  "status": "queued",
  "status_url": "/api/jobs/3a71e80b-1e2f-4e95-b761-99d04a1c5320"
}
```

### 9.4 Poll Processing Job Status

- **Endpoint:** `GET /api/jobs/{job_id}`
- **Response (`200 OK`):**
```json
{
  "job_id": "3a71e80b-1e2f-4e95-b761-99d04a1c5320",
  "file_type": "question_paper",
  "status": "completed",
  "subject_id": "2c88b7a1-49d0-4a12-90ab-1234567890ef",
  "exam_id": "7d1a4c92-0b6e-4c11-a219-55b3f8c21e04",
  "extraction_method": "hybrid_vision_llm",
  "pages_total": 4,
  "pages_ocr_fallback": 1,
  "error_message": null,
  "created_at": "2026-12-24T09:10:00Z",
  "finished_at": "2026-12-24T09:10:14Z"
}
```

### 9.5 Fetch Verified / Extracted Question-CO Mapping (Verification Gate)

- **Endpoint:** `GET /api/exams/{exam_id}/verification`
- **Response (`200 OK`):**
```json
{
  "exam_id": "7d1a4c92-0b6e-4c11-a219-55b3f8c21e04",
  "status": "pending_verification",
  "assessment_name": "Term End Exam",
  "total_paper_marks": 100,
  "sum_of_question_marks": 100,
  "available_cos": [
    { "co_number": 1, "co_code": "CO1", "description": "Explain relational database concepts." },
    { "co_number": 2, "co_code": "CO2", "description": "Design normalized schemas and SQL queries." }
  ],
  "questions": [
    { "id": "q1", "question_label": "Q.1", "part_label": "(a)", "co_number": 1, "max_marks": 5, "display_order": 1, "co_source": "explicit" },
    { "id": "q2", "question_label": "Q.1", "part_label": "(b)", "co_number": 1, "max_marks": 5, "display_order": 2, "co_source": "explicit" },
    { "id": "q3", "question_label": "Q.1", "part_label": "(c)", "co_number": 2, "max_marks": 5, "display_order": 3, "co_source": "inferred" }
  ],
  "raw_extracted_text": "SVKM's NMIMS ... Q.1 (a) [5 Marks] ..."
}
```

### 9.6 Update & Confirm Question-CO Mapping (Unlocks Grid)

- **Endpoint:** `PUT /api/exams/{exam_id}/verification`
- **Request Payload:**
```json
{
  "assessment_name": "Term End Exam",
  "total_paper_marks": 100,
  "confirm_and_unlock": true,
  "has_optional_questions": false,
  "questions": [
    { "id": "q1", "question_label": "Q.1", "part_label": "(a)", "co_number": 1, "max_marks": 5, "display_order": 1 },
    { "id": "q2", "question_label": "Q.1", "part_label": "(b)", "co_number": 1, "max_marks": 5, "display_order": 2 },
    { "id": "q3", "question_label": "Q.1", "part_label": "(c)", "co_number": 2, "max_marks": 5, "display_order": 3 }
  ]
}
```
- **Response (`200 OK`):**
```json
{
  "exam_id": "7d1a4c92-0b6e-4c11-a219-55b3f8c21e04",
  "status": "draft",
  "verified_at": "2026-12-24T09:12:05Z",
  "question_count": 3
}
```

### 9.7 Fetch Full Marks Entry Grid Payload

- **Endpoint:** `GET /api/exams/{exam_id}/grid`
- **Response (`200 OK`):**
```json
{
  "exam": {
    "id": "7d1a4c92-0b6e-4c11-a219-55b3f8c21e04",
    "status": "draft",
    "assessment_name": "Term End Exam",
    "total_paper_marks": 100,
    "last_edited_at": "2026-12-24T09:20:41Z",
    "progress": {
      "students_entered": 42,
      "students_total": 65
    }
  },
  "banner": {
    "institute_name": "SVKM's NMIMS",
    "school_name": "Mukesh Patel School of Technology Management & Engineering",
    "programme": "B.Tech.",
    "branch": "Computer Engineering",
    "year": "Third Year",
    "semester": "Semester V",
    "academic_year": "2026-27",
    "subject_name": "Database Management Systems",
    "faculty_name": "Dr. A. Sharma"
  },
  "questions": [
    { "id": "q1", "question_label": "Q.1", "part_label": "(a)", "co_number": 1, "max_marks": 5, "display_order": 1 },
    { "id": "q2", "question_label": "Q.1", "part_label": "(b)", "co_number": 1, "max_marks": 5, "display_order": 2 }
  ],
  "students": [
    { "id": "s1", "sr_no": 1, "roll_no": "A001", "sap_no": "700123001", "full_name": "Aarav Patel" },
    { "id": "s2", "sr_no": 2, "roll_no": "A002", "sap_no": "700123002", "full_name": "Diya Nair" }
  ],
  "marks": {
    "s1": { "q1": 4.5, "q2": 5 },
    "s2": {}
  }
}
```

### 9.8 Batch Cell Auto-Save

- **Endpoint:** `PATCH /api/exams/{exam_id}/marks`
- **Request Payload:**
```json
{
  "updates": [
    { "student_id": "s1", "question_id": "q1", "marks_obtained": 4.5 },
    { "student_id": "s1", "question_id": "q2", "marks_obtained": 5 },
    { "student_id": "s2", "question_id": "q1", "marks_obtained": null }
  ]
}
```
- **Validation Behavior:** Every update is validated server-side against `exam_questions.max_marks` (`0 <= marks_obtained <= max_marks`). If any cell fails, the batch returns `422 Unprocessable Entity` listing the exact offending `(student_id, question_id)` pairs without committing invalid values.
- **Response (`200 OK`):**
```json
{
  "saved_count": 3,
  "last_edited_at": "2026-12-24T09:21:03Z",
  "progress": {
    "students_entered": 42,
    "students_total": 65
  }
}
```

### 10.9 Live CO Attainment Summary Preview (Phase 3)

- **Endpoint:** `GET /api/exams/{exam_id}/co-summary`
- **Response (`200 OK`):**
```json
{
  "exam_id": "7d1a4c92-0b6e-4c11-a219-55b3f8c21e04",
  "status": "draft",
  "assessment_name": "Internal Continuous Assessment : TEE",
  "banner": {
    "institute_name": "SVKM's NMIMS",
    "school_name": "Mukesh Patel School of Technology Management & Engineering",
    "programme": "B.Tech.",
    "branch": "Computer Engineering",
    "year": "Third Year",
    "semester": "Semester V",
    "academic_year": "2026-27",
    "subject_name": "Database Management Systems",
    "faculty_name": "Dr. A. Sharma"
  },
  "cos": [
    { "co_number": 1, "label": "CO1", "weightage": 30.00 },
    { "co_number": 2, "label": "CO2", "weightage": 20.00 },
    { "co_number": 3, "label": "CO3", "weightage": 50.00 },
    { "co_number": 4, "label": "CO4", "weightage": 0.00 },
    { "co_number": 5, "label": "CO5", "weightage": 0.00 },
    { "co_number": 6, "label": "CO6", "weightage": 0.00 }
  ],
  "students": [
    {
      "student_id": "s1",
      "sr_no": 1,
      "roll_no": "A001",
      "sap_no": "700123001",
      "full_name": "Aarav Patel",
      "has_entered_marks": true,
      "co_breakdown": {
        "CO1": { "achieved": 14.00, "weightage": 30.00, "percent": 46.67 },
        "CO2": { "achieved": 19.00, "weightage": 20.00, "percent": 95.00 },
        "CO3": { "achieved": 28.50, "weightage": 50.00, "percent": 57.00 },
        "CO4": { "achieved": 0.00,  "weightage": 0.00,  "percent": 0.00 },
        "CO5": { "achieved": 0.00,  "weightage": 0.00,  "percent": 0.00 },
        "CO6": { "achieved": 0.00,  "weightage": 0.00,  "percent": 0.00 }
      }
    }
  ]
}
```

### 10.10 Export Sheet (`.xlsx` or `.pdf` — Raw Marks & CO Attainment)

- **Endpoints:**
  - `GET /api/exams/{exam_id}/export?format=xlsx|pdf&type=raw_marks&paper_size=a3` — Exports the raw question-wise marks entry sheet.
  - `GET /api/exams/{exam_id}/export?format=xlsx&type=co_attainment` — Downloads the dual-tab `.xlsx` workbook (`Raw_Marks` + `CO_Attainment` with live `SUMIF` and `% CO ACHIEVED` Excel formulas).
  - `GET /api/exams/{exam_id}/export?format=pdf&type=co_attainment` — Downloads the landscape `.pdf` CO Attainment Summary Sheet (auto-switching `A4` → `A3` if `co_count > 6`).
- **Query Params:**
  - `format`: `xlsx` (default) or `pdf`
  - `type`: `raw_marks` (default) or `co_attainment`
  - `paper_size` (PDF only, optional): `a4` or `a3` (defaults automatically based on column count)
- **Response (`200 OK`):** Binary in-memory stream (`io.BytesIO`)
  - `format=xlsx`: `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
  - `format=pdf`: `Content-Type: application/pdf`
  - `Content-Disposition: attachment; filename="DBMS_TEE_CO_Attainment.xlsx"` (or `.pdf`)

---

## 11. UI/UX Specifications

1. **Faculty Dashboard (`/dashboard`):**
   - Subject cards showing semester, branch, enrolled student count, CO count, and a **"+ New Exam"** button.
   - Exam list per subject displaying live draft progress (e.g., `"Resume Draft — 42/65 students entered"`), `status` badge (`Pending Verification`, `Draft`, `Completed`), `last_edited_at`, and quick **Export** icons.
2. **Course Setup Wizard (`/subjects/new`):**
   - Step 1: Drag-and-drop Student List upload with preview of detected column mapping and duplicate-SAP check.
   - Step 2: Drag-and-drop Course Policy upload with progress bar and editable review of extracted banner metadata and COs.
3. **Question Paper Verification Screen (`/exams/{exam_id}/verify`):**
   - Split-pane view: left side shows the editable 4-row question/CO preview table; right side shows the source document preview/extracted text for instant cross-checking.
   - Prominent **"Confirm & Unlock Marks Sheet"** CTA button.
4. **Marks Entry Workspace (`/exams/{exam_id}`):**
   - Top slim toolbar: Exam title, `Saving... / Saved at HH:MM` indicator, student progress counter, **"Mark Completed"** toggle, **"View CO Attainment Sheet"** tab/button, and **"Export Excel" / "Export PDF"** buttons.
   - Full-viewport AG Grid canvas with the NMIMS top banner, 5 frozen left columns, and 4 frozen yellow stacked header rows.
   - Zero modal interruptions during data entry.
5. **CO Attainment Summary Preview (`/exams/{exam_id}?tab=co-summary`):**
   - Accessible directly via the **"View CO Attainment Sheet"** tab/button next to the raw Marks Entry grid.
   - Displays the live calculated `COx Achieved`, `COx Weightage`, and light-blue shaded bold **`% CO ACHIEVED`** table immediately after marks entry (powered by `GET /api/exams/{exam_id}/co-summary`).
   - Features two prominent one-click export buttons: **"Download Excel (.xlsx)"** and **"Download PDF (.pdf)"** with spinner loading states, automatic file download trigger, and error toast notifications if generation fails.

---

## 12. Edge Cases, Security & Cost Optimization

### 11.1 Domain & Document Edge Cases

| Edge Case | Handling Strategy |
| :--- | :--- |
| **Optional Questions** (e.g., `"Attempt any 2 of 3"`) vs. fixed `100` total marks column | Keep `total_paper_marks = 100` in the fixed left column. Store all optional question parts in `exam_questions` tagged with `is_optional_group`. Set `has_optional_questions = TRUE` so the verification UI displays an informational amber note (`"Sum of all parts: 120 > Paper Max: 100 (Optional questions detected)"`) instead of blocking confirmation. |
| **Nested Sub-Parts** (e.g., `Q6 (bi)`, `Q6 (bii)`, `Q6 (biii)`) | `question_label` stores parent (`Q6`) while `part_label` stores normalized sub-part (`(bi)`, `(bii)`, `(biii)`). Ordered explicitly by `display_order`. |
| **Multi-Page Question Papers with Repeated Headers/Footers** | Preprocess page text by hashing normalized top/bottom 2 lines across pages; lines appearing on `>= 60%` of pages are stripped before LLM input to prevent duplicate question extraction and reduce token usage. |
| **Preventing AI Hallucination on CO Numbers** | 1. Strict JSON Schema enum/integer bounds anchored to the subject's `course_outcomes`.<br>2. Tag inferred COs as `co_source = 'inferred'` and highlight them subtly in the Verification Gate.<br>3. Mandatory human verification before unlocking the marks grid.<br>4. Store `raw_extracted_text` and `raw_ai_snapshot_json` on every exam for full auditability. |
| **Leading Zeros & Scientific Notation in `Sap No.`** | Parse `sap_no` as explicit `dtype=str` in `pandas`; store as `VARCHAR(50)` in PostgreSQL; write with explicit text cell format (`@`) in `openpyxl`. |
| **Absent / Unattempted Students vs. Zero Marks** | Unentered/absent cells remain `NULL` (blank in UI & exports). Explicit `0` is preserved as `0`. Progress counts distinguish blank from `0`. |
| **Decimal Marks (Half / Quarter Marks)** | Column type `NUMERIC(6,2)` avoids floating-point rounding drift (`3.5`, `4.25` stay exact). |
| **Duplicate File Uploads / Accidental Re-runs** | Compute SHA-256 checksum on upload to warn if an identical file was already uploaded for the same subject/exam. |

### 11.2 Security & Access Control

- **Authentication & Authorization:** Short-lived JWT access tokens (`30 min`) + `HttpOnly` refresh cookies. Every API route verifies `subject.owner_user_id == current_user.id` (or `role == 'admin'`) so faculty can never view or edit another faculty member's subjects, rosters, or marks.
- **File Upload Hardening:**
  - Strict size limits (`10 MB` for `.xlsx`/`.csv`, `25 MB` for `.pdf`/`.docx`).
  - Dual MIME type validation: check file extension **and** magic bytes (`python-magic`), rejecting executables, macros (`.xlsm`), and password-protected archives.
  - Files stored in private S3/R2 buckets under random UUID keys; served only through authenticated API endpoints or short-lived presigned URLs.
- **Rate Limiting:** Redis-backed rate limiting (e.g., `slowapi`) — `10` document uploads per minute per user, `120` cell auto-save `PATCH` requests per minute per user.
- **Prompt Injection Defense:** Wrap extracted document text inside clear delimiters in LLM prompts and treat all document content as untrusted data, restricting output strictly via server-enforced JSON Schema.
- **Input Sanitization:** Parameterized SQL queries only (SQLAlchemy 2.0) and strict Jinja2 auto-escaping inside `WeasyPrint` HTML templates to prevent XSS/SSRF during PDF rendering.

### 11.3 Cost Optimization

- **Python-First Extraction:** Digital PDFs and `.docx` files incur **$0 OCR cost**.
- **Per-Page OCR Routing:** Only failed pages (typically 10–20% of mixed documents) are sent to the Vision LLM or PaddleOCR.
- **One-Time Course Setup:** Extracting and persisting `course_outcomes` and `banner_metadata` once per semester avoids re-sending Course Policy PDFs during every exam.
- **Compact Structured Prompts:** Strip repeated page headers/footers and pass only the concise `course_outcomes` array (`{co_number, description}`) rather than raw multi-page policy prose during Phase 2 CO linking.

---

## 13. Deployment Plan & Operational Readiness

### Containerized Production Topology (`docker-compose`)

```
[Internet] ──► [Caddy / Nginx (TLS, gzip, 25MB body limit)]
                    │
        ┌───────────┴───────────┐
        ▼                       ▼
  [Next.js Web]          [FastAPI API (2–4 workers)]
                                │
             ┌──────────────────┼──────────────────┐
             ▼                  ▼                  ▼
      [PostgreSQL 16]      [Redis 7]        [S3 / R2 Bucket]
                                │
                                ▼
                     [ARQ / Celery Workers]
                     (PyMuPDF, pdfplumber,
                      openpyxl, WeasyPrint,
                      LLM / Vision Fallback)
```

### Rollout & Reliability Checklist

- **Environment Secrets:** Inject `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`, `S3_*`, and `LLM_API_KEY` via secret manager / `.env` (never committed to Git).
- **Database Migrations:** Managed via **Alembic** executed prior to rolling API container updates.
- **Automated Backups:** Daily `pg_dump` snapshots pushed to encrypted object storage with `14–30 day` retention (zero tolerance for marks loss).
- **Observability:** Structured JSON logging (request ID, `job_id`, `extraction_method`, `pages_ocr_fallback`, LLM token usage), health checks (`/healthz`, `/readyz`), and Sentry error tracking on API + worker processes.
- **Queue Resilience:** Dead-letter/retry policy (`max_retries = 2`, exponential backoff) on transient Vision/LLM API timeouts (`429` / `5xx`), surfacing clear human-readable failure messages in `processing_jobs.error_message` with a one-click **"Retry"** button in the UI.
- **Pre-Launch Verification:** Load-test with `30+` simulated concurrent users uploading PDFs, editing grid cells via debounced `PATCH`, and exporting `.xlsx`/`.pdf` simultaneously to validate p95 `PATCH` latency `< 100ms` and zero queue starvation.

---

## 14. Production Scalability & Concurrency (30+ Parallel Users)

Because this pipeline runs directly on the main production website, it is engineered to sustain **at least 30 parallel concurrent faculty users** performing file uploads, OCR/LLM parsing, live auto-saving, and dual Excel/PDF exports simultaneously without HTTP timeouts, UI freezing, or memory exhaustion.

### 14.1 High-Concurrency Production Architecture

```mermaid
flowchart TB
    USERS["30+ Concurrent Faculty Users\n(Uploads · Live Auto-Save · CO Preview · Exports)"]
    PROXY["Nginx / Reverse Proxy\n(TLS · gzip · 25MB Limit · IP Rate Limiting)"]
    API["Gunicorn + Uvicorn Workers\n(4 Async Workers · FastAPI · Per-User Rate Limits)"]

    subgraph CacheAndQueue["Redis 7 (Cache + Broker)"]
        CACHE["Result Cache\n(Policy/COs · co-summary ·\nExport Bytes keyed by\nexam_id + last_edited_at)"]
        QUEUE["Task Queue\n(Celery / ARQ Job Broker)"]
    end

    subgraph Workers["Background Worker Pool (Controlled Concurrency)"]
        W_DOC["Document / OCR / LLM Workers\n(concurrency: 6–8 · Retry/Backoff)"]
        W_EXP["Large Export Workers\n(.xlsx openpyxl · .pdf WeasyPrint)"]
    end

    subgraph DataLayer["Persistence & Object Storage"]
        PGB["PgBouncer / SQLAlchemy Async Pool"]
        PG[("PostgreSQL 16\n(Indexed UPSERTs on\nexam_id, student_id, question_id)")]
        S3[("S3-Compatible Storage\n(Cloudflare R2 / AWS S3 / MinIO)")]
    end

    USERS --> PROXY --> API
    API -->|"Read / Write Cache"| CACHE
    API -->|"202 Accepted + job_id"| QUEUE
    API -->|"Atomic Batch UPSERT"| PGB --> PG
    API -->|"Stream Uploads / Presigned URLs"| S3

    QUEUE --> W_DOC
    QUEUE --> W_EXP
    W_DOC --> S3
    W_DOC --> PGB
    W_EXP --> PGB
    W_EXP -->|"Store Cached Export Hash"| CACHE
```

### 14.2 Async Task Queuing (Non-Blocking Heavy Work)

- **Immediate `202 Accepted` Responses:** Every heavy operation returns HTTP **`202 Accepted`** with a `job_id` in `< 200ms` instead of holding open HTTP worker connections:
  - PDF/Word (`.pdf`, `.docx`) text and table extraction.
  - Per-page OCR fallback (Vision LLM or PaddleOCR).
  - LLM structured output extraction & CO-linking.
  - Large `.xlsx` / `.pdf` exports (e.g., classes with `100+` students or `30+` question columns).
- **Separated Celery / ARQ Queues with Controlled Concurrency:**
  - `queue:document_parsing` — `concurrency = 6–8` workers tuned to memory and upstream Vision/LLM rate limits.
  - `queue:exports` — `concurrency = 4` workers so heavy `WeasyPrint` PDF renders never starve interactive document uploads or API requests.
- **Polling & Streaming:** Clients poll `GET /api/jobs/{job_id}` (exponential backoff starting at `2s`) or subscribe via SSE (`GET /api/jobs/{job_id}/stream`) powered by Redis Pub/Sub.

### 14.3 Caching Strategy (Redis)

Unchanged metadata, summaries, and export artifacts are served directly from **Redis** in `< 5ms` without recomputing or re-rendering:

| Cached Artifact | Redis Key Pattern | TTL / Invalidation Strategy |
| :--- | :--- | :--- |
| **Course Policy & CO Metadata** | `subject:{subject_id}:policy_cos` | `24h` TTL; invalidated immediately on policy re-upload or manual CO edit. |
| **Live CO Attainment Summary** | `exam:{exam_id}:co_summary:{last_edited_at_hash}` | `6h` TTL; cache key includes SHA-256 hash of `exam_id + last_edited_at` so any saved mark automatically busts the stale entry. |
| **Generated Excel (`.xlsx`) Export** | `exam:{exam_id}:export:xlsx:{type}:{last_edited_at_hash}` | `2h` TTL (bounded max size `5 MB`/object in Redis; fallback to S3 object key for oversized files). Served instantly if faculty re-download without editing marks. |
| **Generated PDF (`.pdf`) Export** | `exam:{exam_id}:export:pdf:{type}:{paper_size}:{last_edited_at_hash}` | `2h` TTL; keyed identically by `exam_id + last_edited_at` hash for instant repeat downloads. |

- **Zero Stale Data Guarantee:** Because every atomic mark `PATCH` updates `exams.last_edited_at = NOW()` inside the same database transaction, the computed cache key hash changes automatically on every single edit.

### 14.4 Database & API Optimizations

- **PostgreSQL Connection Pooling:**
  - Deploy **PgBouncer** (transaction pooling mode) in front of PostgreSQL 16 (or tuned SQLAlchemy async pool: `pool_size=15`, `max_overflow=15`, `pool_pre_ping=True`, `pool_recycle=1800`) to handle bursts from 4 Uvicorn workers + background workers without exhausting `max_connections`.
- **Covering Indexes:**
  - Composite unique index on `student_marks (exam_id, student_id, question_id)` for O(log N) conflict resolution during `UPSERT` and fast range scans during aggregation.
  - Ordered index on `exam_questions (exam_id, display_order)` and `students (subject_id, sr_no)`.
- **Atomic Batch UPSERTs (Zero Row-Lock Contention):**
  - Debounced auto-save `PATCH` requests send only dirty cells and execute a single sorted batch `INSERT ... ON CONFLICT (exam_id, student_id, question_id) DO UPDATE` sorted deterministically by `(student_id, question_id)` so concurrent transactions never deadlock.
- **Process Model & Reverse Proxy:**
  - Run **Gunicorn** managing **4 Uvicorn async workers** (`gunicorn app.main:app -k uvicorn.workers.UvicornWorker -w 4`) behind **Nginx** (or Caddy) with TLS termination, gzip compression, `client_max_body_size 25M`, and keep-alive tuning.
- **Rate Limiting & Upstream Resilience:**
  - Dual Redis-backed rate limits at both Nginx (per-IP burst guard) and FastAPI (per-user limits: e.g., `10` uploads/min, `120` auto-save `PATCH`/min, `10` exports/min).
  - Graceful **retry with exponential backoff + jitter** (`max_retries = 3`, respecting `Retry-After` headers) for external Vision/LLM API `429 Too Many Requests` and transient `5xx` responses, plus circuit-breaker fallback warnings surfaced cleanly in the UI.

### 14.5 Memory & File Safety

- **Pure In-Memory Export Streaming (`io.BytesIO`):**
  - All `openpyxl` `.xlsx` workbooks and `WeasyPrint` `.pdf` documents are generated and streamed strictly through `io.BytesIO()` buffers — **zero temporary files** written to local disk, eliminating temp-directory leaks, orphaned files, and container storage exhaustion under heavy concurrent downloads.
  - Explicitly close buffers and release large workbook objects promptly after streaming so worker RSS memory stays flat across thousands of exports.
- **S3-Compatible Object Storage (R2 / S3 / MinIO):**
  - All uploaded academic documents (`.xlsx`, `.csv`, `.pdf`, `.docx`) are streamed directly to private S3-compatible object storage under immutable UUID keys — never stored on the application server's local filesystem.
  - Enables horizontal scaling to multiple API/worker nodes without shared disk volumes.
