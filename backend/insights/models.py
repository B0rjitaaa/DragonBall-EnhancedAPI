"""Snapshots and sync history for Time Chamber meta insights."""
from django.db import models
from django.utils import timezone


class InsightsSnapshot(models.Model):
    """Cached JSON payload fetched from Time Chamber (Ranked Ladder or Events)."""

    class Source(models.TextChoices):
        RANKED = "ranked", "Ranked Ladder"
        EVENTS = "events", "Tournaments"

    source = models.CharField(max_length=16, choices=Source.choices)
    # Empty string means the default/current season returned when no season filter is passed.
    season = models.CharField(max_length=64, blank=True, default="")
    fetched_at = models.DateTimeField(default=timezone.now, db_index=True)
    payload = models.JSONField(default=dict)

    class Meta:
        ordering = ["-fetched_at"]
        constraints = [
            models.UniqueConstraint(fields=["source", "season"], name="unique_insights_snapshot"),
        ]

    def __str__(self):
        label = self.season or "current"
        return f"{self.get_source_display()} ({label}) @ {self.fetched_at:%Y-%m-%d %H:%M}"


class LeaderDeckCache(models.Model):
    """Cached per-leader deck breakdown (main / z / sidedIn / sidedOut) fetched on demand."""

    leader_number = models.CharField(max_length=40, db_index=True)
    season = models.CharField(max_length=64, blank=True, default="")
    fetched_at = models.DateTimeField(default=timezone.now, db_index=True)
    payload = models.JSONField(default=dict)

    class Meta:
        ordering = ["-fetched_at"]
        constraints = [
            models.UniqueConstraint(fields=["leader_number", "season"], name="unique_leader_deck_cache"),
        ]

    def __str__(self):
        label = self.season or "current"
        return f"{self.leader_number} ({label})"


class InsightsSyncRun(models.Model):
    """History of automatic (hourly) and manual Time Chamber sync runs."""

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SUCCESS = "success", "Success"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    ranked_leaders = models.PositiveIntegerField(default=0)
    event_archetypes = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"InsightsSyncRun #{self.pk} ({self.status})"
