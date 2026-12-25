# CO-PO Marks Entry Sheet Generator (SVKM's NMIMS)

Simple end-to-end Docker setup. No local Python `.venv`, PostgreSQL, or Redis installation required. Full architecture spec: [PROJECT_SPEC.md](./PROJECT_SPEC.md).

---

## Prerequisites

- **Docker Desktop** installed and running.
- An **AI API key** (Groq or Gemini).

---

## 1. Setup Environment File (`.env`)

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Open `.env` and set your AI API key:

### Option A — Groq Key (`gsk_...`)
```env
LLM_PROVIDER=openai_compatible
LLM_API_KEY=your_groq_api_key_here
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b
VISION_LLM_MODEL=openai/gpt-oss-120b
```

### Option B — Gemini Key (`AIza...`)
```env
LLM_PROVIDER=gemini
LLM_API_KEY=your_gemini_api_key_here
LLM_BASE_URL=
LLM_MODEL=gemini-2.0-flash
VISION_LLM_MODEL=gemini-2.0-flash
```

*(PostgreSQL and Redis settings are already wired automatically inside Docker.)*

---

## 2. Build & Start Everything (1 Command)

Run from the project root folder:

```powershell
docker compose up --build -d
```

This automatically starts:
1. **PostgreSQL 16** (`localhost:5433` — mapped from container `5432` to avoid conflicting with local Windows PostgreSQL)
2. **Redis 7** (`localhost:6379`)
3. **FastAPI Backend** (`localhost:8000`) — runs `alembic upgrade head` migrations automatically on startup
4. **ARQ Background Worker** — handles document parsing, OCR fallback, and AI CO-linking
5. **Next.js Frontend** (`localhost:3000`)

---

## 3. Open the App

- **Frontend Workspace:** `http://localhost:3000`
- **Backend API Docs (Swagger):** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/healthz`
- **Ready Check (DB + Redis):** `http://localhost:8000/readyz`

---

## 4. Common Daily Commands

```powershell
# Start (already built)
docker compose up -d

# Check container status
docker compose ps

# View live logs (all services)
docker compose logs -f

# View logs for one service
docker compose logs -f backend
docker compose logs -f worker
docker compose logs -f frontend

# Restart after changing .env
docker compose up -d backend worker

# Stop everything (keeps database data)
docker compose down
```

---

## 5. Database Commands (Create, Empty, Delete Schema & Data)

```powershell
# --- CREATE SCHEMA / TABLES ---
# Apply all Alembic migrations (creates all tables, enums, and indexes)
docker compose exec backend alembic upgrade head

# --- INSPECT TABLES ---
# List all tables in copo_db
docker compose exec -T postgres psql -U copo_user -d copo_db -c "\dt"

# Check migration version
docker compose exec backend alembic current

# --- EMPTY DATA ONLY (Keep Tables) ---
# Deletes all rows from every table and resets IDs
docker compose exec -T postgres psql -U copo_user -d copo_db -c "TRUNCATE TABLE student_marks, exam_questions, exams, processing_jobs, students, course_outcomes, subjects, users RESTART IDENTITY CASCADE;"

# --- DELETE SCHEMA / TABLES (Keep Postgres Running) ---
# Drops all tables and enums created by Alembic
docker compose exec backend alembic downgrade base

# --- RECREATE SCHEMA FROM SCRATCH (Drop + Recreate Tables) ---
docker compose exec backend alembic downgrade base
docker compose exec backend alembic upgrade head

# --- FULL RESET (Delete Database Volume + All Data + Rebuild) ---
docker compose down -v
docker compose up --build -d
```

---

## 6. How to Use (Quick Workflow)

1. **Create Subject** on the dashboard.
2. **Phase 1 (Once per Subject):** Select the **Student List (`.xlsx/.csv`)** and **Course Policy (`.pdf/.docx`)**, then click **Submit & Complete Setup →**. Once saved, setup locks automatically (click **🔓 Unlock & Re-upload Setup** anytime to replace).
3. **Phase 2 (Per Exam):** Upload the **Question Paper (`.pdf/.docx`)** and click **Upload Question Paper & Create Mapping →**.
4. **Verify Mapping:** Review/edit extracted `Question / Part / CO / Total Marks` (or click **↻ Re-analyze CO Mapping**), then click **Confirm & Unlock Marks Sheet →**.
5. **Enter Marks & Export:** Enter marks (auto-saved continuously), then open **View CO Attainment Sheet →** to preview and download **Excel (`.xlsx` with live formulas)** or **PDF (`.pdf`)**.
