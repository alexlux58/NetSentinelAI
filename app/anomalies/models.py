"""
Data model for detected network anomalies.

Each row represents a single anomaly event produced by the autoencoder
inference pipeline. Grafana queries this table via the DRF API to
populate its anomaly timeline and severity breakdown panels.
"""

from django.db import models


class Severity(models.TextChoices):
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"
    CRITICAL = "critical", "Critical"


class NetworkAnomaly(models.Model):
    """A single anomaly detected in network telemetry."""

    timestamp = models.DateTimeField(
        db_index=True,
        help_text="UTC time the anomaly was detected",
    )

    source_ip = models.GenericIPAddressField(
        blank=True,
        null=True,
        help_text="Originating IP address (v4 or v6)",
    )

    service = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Service or application name (e.g. nginx, dns, ssh)",
    )

    feature = models.CharField(
        max_length=64,
        help_text="Feature that spiked (e.g. bytes_in, packets_out, latency_ms)",
    )

    feature_value = models.FloatField(
        help_text="Observed value of the anomalous feature",
    )

    reconstruction_error = models.FloatField(
        db_index=True,
        help_text="Autoencoder reconstruction error (MSE) — higher = more anomalous",
    )

    threshold = models.FloatField(
        default=0.0,
        help_text="Error threshold that was active when this anomaly was flagged",
    )

    severity = models.CharField(
        max_length=10,
        choices=Severity.choices,
        default=Severity.LOW,
        db_index=True,
        help_text="Severity bucket derived from the reconstruction error",
    )

    raw_payload = models.JSONField(
        blank=True,
        null=True,
        help_text="Full original telemetry payload for forensic review",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp"]
        verbose_name = "Network Anomaly"
        verbose_name_plural = "Network Anomalies"
        indexes = [
            models.Index(fields=["severity", "-timestamp"], name="idx_severity_ts"),
            models.Index(fields=["service", "-timestamp"], name="idx_service_ts"),
        ]

    def __str__(self):
        return (
            f"[{self.severity.upper()}] {self.feature} "
            f"from {self.source_ip or self.service} "
            f"@ {self.timestamp:%Y-%m-%d %H:%M:%S} "
            f"(err={self.reconstruction_error:.4f})"
        )
