"""REST endpoints for Time Chamber meta insights."""
from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import InsightsSyncRun
from .services import build_insights_response, build_leader_detail_response
from .tasks import LOCK_KEY, sync_insights


class InsightsView(APIView):
    """GET /api/insights/?source=ranked|events&season=..."""

    def get(self, request):
        source = (request.query_params.get("source") or "ranked").strip().lower()
        season = (request.query_params.get("season") or "").strip()
        return Response(build_insights_response(source=source, season=season))


class InsightsLeaderDetailView(APIView):
    """GET /api/insights/leader/<card_number>/?source=ranked|events&season=..."""

    def get(self, request, card_number: str):
        source = (request.query_params.get("source") or "ranked").strip().lower()
        season = (request.query_params.get("season") or "").strip()
        return Response(build_leader_detail_response(card_number, source=source, season=season))


class InsightsSyncView(APIView):
    """GET: last 10 sync runs. POST: trigger a manual sync (202 Accepted or 409 Conflict if running)."""

    def get(self, request):
        runs = InsightsSyncRun.objects.all()[:10]
        return Response({
            "syncing": bool(cache.get(LOCK_KEY)),
            "runs": [
                {
                    "id": r.id,
                    "started_at": r.started_at,
                    "finished_at": r.finished_at,
                    "status": r.status,
                    "ranked_leaders": r.ranked_leaders,
                    "event_archetypes": r.event_archetypes,
                    "error": r.error,
                }
                for r in runs
            ],
        })

    def post(self, request):
        if cache.get(LOCK_KEY):
            return Response(
                {"detail": "An insights sync is already running"},
                status=status.HTTP_409_CONFLICT,
            )
        task = sync_insights.delay()
        return Response({"task_id": task.id, "queued": True}, status=status.HTTP_202_ACCEPTED)
