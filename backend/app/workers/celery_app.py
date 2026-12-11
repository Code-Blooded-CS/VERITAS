"""Celery application configuration for asynchronous research jobs."""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()
broker_url = settings.redis_url or "memory://"

celery_app = Celery(
    "veritas",
    broker=broker_url,
    backend=settings.redis_url or "cache+memory://",
)
celery_app.conf.task_serializer = "json"
celery_app.conf.result_serializer = "json"
celery_app.conf.accept_content = ["json"]
