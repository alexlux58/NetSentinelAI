"""URL routing for the anomalies API."""

from django.urls import path

from . import views

app_name = "anomalies"

urlpatterns = [
    # Aggregate / lightweight endpoints (must precede the <int:pk> pattern)
    path(
        "anomalies/summary/",
        views.anomaly_summary,
        name="anomaly-summary",
    ),
    path(
        "anomalies/timeline/",
        views.anomaly_timeline,
        name="anomaly-timeline",
    ),
    path(
        "anomalies/stats/",
        views.anomaly_stats,
        name="anomaly-stats",
    ),
    # List + Create
    path(
        "anomalies/",
        views.AnomalyListCreateView.as_view(),
        name="anomaly-list-create",
    ),
    # Single record detail
    path(
        "anomalies/<int:pk>/",
        views.AnomalyDetailView.as_view(),
        name="anomaly-detail",
    ),
]
