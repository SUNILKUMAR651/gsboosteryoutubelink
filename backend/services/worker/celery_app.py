from __future__ import annotations

from celery import Celery
from kombu import Queue

from services.api.app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "boardverse_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=3600,
    task_soft_time_limit=3300,
    broker_connection_retry_on_startup=True,
    task_queues=(
        Queue("ingestion"),
        Queue("frames"),
        Queue("vision"),
        Queue("ocr"),
        Queue("ai_vision"),
        Queue("reconstruction"),
        Queue("verification"),
        Queue("pdf"),
        Queue("cleanup"),
    ),
    task_default_queue="ingestion",
)


@celery_app.task(bind=True, name="boardverse.process_lecture_job", max_retries=3, default_retry_delay=15)
def process_lecture_job_task(self, job_id: str) -> dict:
    from services.worker.pipeline import execute_lecture_job

    try:
        return execute_lecture_job(job_id)
    except Exception as exc:
        raise self.retry(exc=exc)
