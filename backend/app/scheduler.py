"""Run one instance: python -m backend.app.scheduler"""
import logging
import time

from redis import Redis

from backend.app import queue
from backend.app.config import get_settings
from backend.app.db import session_factory
from backend.app.logs import configure
from backend.app.services.monitoring import tick

if __name__ == "__main__":
    configure()
    while True:
        try:
            Redis.from_url(get_settings().redis_url).set("scitrace:scheduler", "1", ex=90)
            with session_factory()() as db:
                tick(db, queue.enqueue)
        except Exception as error:
            logging.getLogger("scitrace.scheduler").error("tick failed: %s", type(error).__name__)
        time.sleep(30)
