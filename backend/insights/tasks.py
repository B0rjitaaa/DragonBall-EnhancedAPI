"""Celery tasks for syncing Time Chamber insights."""
from __future__ import annotations

import logging

from celery import shared_task
from django.core.cache import cache

from .services import sync_all

logger = logging.getLogger(__name__)

LOCK_KEY = "sync-insights-lock"
LOCK_TIMEOUT = 60 * 10  # 10 minutes


@shared_task(name="insights.tasks.sync_insights")
def sync_insights() -> dict:
    """Hourly (and manual) sync of Time Chamber ranked & tournament insights."""
    if not cache.add(LOCK_KEY, "1", LOCK_TIMEOUT):
        logger.info("Insights sync already running; skipping.")
        return {"skipped": True}
    try:
        return sync_all()
    finally:
        cache.delete(LOCK_KEY)
