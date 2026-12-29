"""Run with: python -m backend.app.worker  (Linux, macOS or WSL)."""

from redis import Redis
from rq import Worker

from backend.app.config import get_settings
from backend.app.logs import configure
from backend.app.queue import QUEUE_NAME

if __name__ == "__main__":
    configure()
    connection = Redis.from_url(get_settings().redis_url)
    Worker([QUEUE_NAME], connection=connection).work(with_scheduler=True)  # scheduler runs retries
