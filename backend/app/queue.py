from redis import Redis
from rq import Queue, Retry

from backend.app.config import get_settings
from backend.app.services.ingestion import MAX_ATTEMPTS, process_job

QUEUE_NAME = "scitrace"


def enqueue(job_id: str) -> None:
    connection = Redis.from_url(get_settings().redis_url, socket_connect_timeout=3)
    Queue(QUEUE_NAME, connection=connection).enqueue(
        process_job, job_id, job_id=job_id, job_timeout=900,
        retry=Retry(max=MAX_ATTEMPTS - 1, interval=[10, 60]),
    )
