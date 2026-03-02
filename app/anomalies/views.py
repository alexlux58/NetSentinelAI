"""
API views for the anomalies app.

Endpoints are designed for two consumers:
  1. Grafana dashboards  — GET list, GET summary, GET timeline
  2. ML inference pipeline — POST to record new anomalies
"""

from django.db.models import Count, Avg, Max
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import generics, status
from rest_framework.decorators import api_view
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.response import Response

from .filters import NetworkAnomalyFilter
from .models import NetworkAnomaly
from .serializers import (
    AnomalySummarySerializer,
    NetworkAnomalySerializer,
    NetworkAnomalyWriteSerializer,
)


class AnomalyListCreateView(generics.ListCreateAPIView):
    """
    GET  /api/anomalies/         — paginated list (Grafana table panel)
    POST /api/anomalies/         — record a new anomaly (ML pipeline)
    """

    queryset = NetworkAnomaly.objects.all()
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = NetworkAnomalyFilter
    search_fields = ["source_ip", "service", "feature"]
    ordering_fields = [
        "timestamp",
        "reconstruction_error",
        "severity",
        "feature_value",
    ]
    ordering = ["-timestamp"]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return NetworkAnomalyWriteSerializer
        return NetworkAnomalySerializer


class AnomalyDetailView(generics.RetrieveAPIView):
    """GET /api/anomalies/<id>/ — single anomaly with full payload."""

    queryset = NetworkAnomaly.objects.all()
    serializer_class = NetworkAnomalySerializer


@api_view(["GET"])
def anomaly_summary(request):
    """
    GET /api/anomalies/summary/

    Returns anomaly counts grouped by severity.
    Grafana stat / pie-chart panels consume this.
    """
    qs = NetworkAnomaly.objects.values("severity").annotate(
        count=Count("id"),
    ).order_by("severity")

    serializer = AnomalySummarySerializer(qs, many=True)
    return Response(serializer.data)


@api_view(["GET"])
def anomaly_timeline(request):
    """
    GET /api/anomalies/timeline/?hours=24

    Returns recent anomalies as a lightweight time-series array
    suitable for Grafana's JSON datasource or a timeseries panel.
    """
    hours = int(request.query_params.get("hours", 24))
    since = timezone.now() - timezone.timedelta(hours=hours)

    qs = (
        NetworkAnomaly.objects
        .filter(timestamp__gte=since)
        .values_list(
            "timestamp",
            "reconstruction_error",
            "severity",
            "feature",
            "source_ip",
        )
        .order_by("timestamp")
    )

    data = [
        {
            "timestamp": row[0],
            "reconstruction_error": row[1],
            "severity": row[2],
            "feature": row[3],
            "source_ip": row[4],
        }
        for row in qs
    ]
    return Response(data)


@api_view(["GET"])
def anomaly_stats(request):
    """
    GET /api/anomalies/stats/

    Quick aggregate statistics — total count, avg error, max error.
    """
    agg = NetworkAnomaly.objects.aggregate(
        total=Count("id"),
        avg_error=Avg("reconstruction_error"),
        max_error=Max("reconstruction_error"),
    )
    return Response(agg)
