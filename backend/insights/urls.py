from django.urls import path

from .views import InsightsLeaderDetailView, InsightsSyncView, InsightsView

urlpatterns = [
    path("", InsightsView.as_view(), name="insights-overview"),
    path("sync/", InsightsSyncView.as_view(), name="insights-sync"),
    path("leader/<str:card_number>/", InsightsLeaderDetailView.as_view(), name="insights-leader"),
]
