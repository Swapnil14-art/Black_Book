# CO-PO Marks Entry Sheet Generator

Full Docker setup — no Python `.venv` or local PostgreSQL/Redis setup needed.

## 1. Configure `.env`

Make sure `.env` exists (copy from `.env.example` if missing) and paste your AI API key in `LLM_API_KEY`.

## 2. Start Everything (1 Command)

```powershell
docker compose up --build -d
```

This automatically starts PostgreSQL, Redis, runs Alembic DB migrations, starts the FastAPI Backend, ARQ Background Worker, and Next.js Frontend.

## 3. Useful Commands

```powershell
# View logs
docker compose logs -f

# Stop everything
docker compose down
```

## 4. URLs

- **Frontend:** `http://localhost:3000`
- **Backend Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/healthz`
- **DB + Redis Ready Check:** `http://localhost:8000/readyz`
