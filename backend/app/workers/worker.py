from typing import Any

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.workers.tasks import (
    process_course_policy_job,
    process_question_paper_job,
    process_student_list_job,
)

settings = get_settings()


async def ping_worker(ctx: dict[str, Any]) -> str:
    """Smoke-test task for verifying ARQ + Redis connectivity."""
    return "pong"


class WorkerSettings:
    functions = [
        ping_worker,
        process_student_list_job,
        process_course_policy_job,
        process_question_paper_job,
    ]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = settings.worker_max_jobs
    job_timeout = 300
    keep_result = 3600
