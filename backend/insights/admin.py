from django.contrib import admin

from .models import InsightsSnapshot, InsightsSyncRun, LeaderDeckCache


@admin.register(InsightsSnapshot)
class InsightsSnapshotAdmin(admin.ModelAdmin):
    list_display = ("source", "season", "fetched_at")
    list_filter = ("source",)


@admin.register(LeaderDeckCache)
class LeaderDeckCacheAdmin(admin.ModelAdmin):
    list_display = ("leader_number", "season", "fetched_at")
    search_fields = ("leader_number",)


@admin.register(InsightsSyncRun)
class InsightsSyncRunAdmin(admin.ModelAdmin):
    list_display = ("id", "started_at", "finished_at", "status", "ranked_leaders", "event_archetypes")
    list_filter = ("status",)
