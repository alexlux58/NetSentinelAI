"""DRF serializers for the anomalies API."""

from rest_framework import serializers

from .models import NetworkAnomaly


class NetworkAnomalySerializer(serializers.ModelSerializer):
    """Full representation used for list / detail / Grafana queries."""

    class Meta:
        model = NetworkAnomaly
        fields = [
            "id",
            "timestamp",
            "source_ip",
            "service",
            "feature",
            "feature_value",
            "reconstruction_error",
            "threshold",
            "severity",
            "raw_payload",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class NetworkAnomalyWriteSerializer(serializers.ModelSerializer):
    """
    Accepts anomaly records from the ML inference pipeline.
    Severity is auto-calculated from reconstruction_error if omitted.
    """

    class Meta:
        model = NetworkAnomaly
        fields = [
            "timestamp",
            "source_ip",
            "service",
            "feature",
            "feature_value",
            "reconstruction_error",
            "threshold",
            "severity",
            "raw_payload",
        ]

    def validate(self, attrs):
        error = attrs.get("reconstruction_error", 0)
        if "severity" not in attrs or not attrs["severity"]:
            if error >= 1.0:
                attrs["severity"] = "critical"
            elif error >= 0.5:
                attrs["severity"] = "high"
            elif error >= 0.2:
                attrs["severity"] = "medium"
            else:
                attrs["severity"] = "low"
        return attrs


class AnomalySummarySerializer(serializers.Serializer):
    """Aggregated counts by severity — lightweight payload for Grafana stat panels."""

    severity = serializers.CharField()
    count = serializers.IntegerField()
