"""
django-filter FilterSet for the NetworkAnomaly model.

Allows Grafana (or any HTTP client) to narrow results with query params:
  ?severity=high
  ?service=nginx
  ?timestamp_after=2026-03-01T00:00:00Z
  ?reconstruction_error_min=0.5
"""

import django_filters

from .models import NetworkAnomaly


class NetworkAnomalyFilter(django_filters.FilterSet):
    timestamp_after = django_filters.IsoDateTimeFilter(
        field_name="timestamp", lookup_expr="gte"
    )
    timestamp_before = django_filters.IsoDateTimeFilter(
        field_name="timestamp", lookup_expr="lte"
    )
    reconstruction_error_min = django_filters.NumberFilter(
        field_name="reconstruction_error", lookup_expr="gte"
    )
    reconstruction_error_max = django_filters.NumberFilter(
        field_name="reconstruction_error", lookup_expr="lte"
    )

    class Meta:
        model = NetworkAnomaly
        fields = [
            "severity",
            "service",
            "feature",
            "source_ip",
        ]
