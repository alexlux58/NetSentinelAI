"""
Management command: run_detection
──────────────────────────────────
Pulls recent network metrics from Prometheus and syslog error counts from
Elasticsearch, assembles a feature vector, feeds it through the trained
autoencoder, and persists any anomalies to the Django database.

Usage
    # single pass
    python manage.py run_detection

    # continuous loop (every 30 s)
    python manage.py run_detection --loop --interval 30

    # override model path
    python manage.py run_detection --model-dir /app/ml_models/v2
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

import numpy as np
import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from anomalies.models import NetworkAnomaly
from ml_engine.autoencoder import FEATURE_NAMES, NetworkAutoencoder

logger = logging.getLogger("netsentinel.detection")


# ──────────────────────────────────────────────────────────────────────
# Prometheus helpers
# ──────────────────────────────────────────────────────────────────────

def _prom_instant_query(prom_url: str, query: str) -> float:
    """Execute a PromQL instant query and return the scalar value (or 0)."""
    try:
        resp = requests.get(
            f"{prom_url}/api/v1/query",
            params={"query": query},
            timeout=10,
        )
        resp.raise_for_status()
        results = resp.json().get("data", {}).get("result", [])
        if results:
            return float(results[0]["value"][1])
    except Exception as exc:
        logger.warning("Prometheus query failed (%s): %s", query, exc)
    return 0.0


def fetch_prometheus_metrics(prom_url: str) -> dict[str, float]:
    """
    Pull the four byte/packet counters from Prometheus.

    The PromQL queries below target the `node_exporter` naming convention.
    In production you would adapt these to match your actual metric names.
    """
    lookback = "5m"
    return {
        "bytes_in": _prom_instant_query(
            prom_url,
            f"rate(node_network_receive_bytes_total{{device='eth0'}}[{lookback}])",
        ),
        "bytes_out": _prom_instant_query(
            prom_url,
            f"rate(node_network_transmit_bytes_total{{device='eth0'}}[{lookback}])",
        ),
        "packets_in": _prom_instant_query(
            prom_url,
            f"rate(node_network_receive_packets_total{{device='eth0'}}[{lookback}])",
        ),
        "packets_out": _prom_instant_query(
            prom_url,
            f"rate(node_network_transmit_packets_total{{device='eth0'}}[{lookback}])",
        ),
    }


# ──────────────────────────────────────────────────────────────────────
# Elasticsearch helpers
# ──────────────────────────────────────────────────────────────────────

def fetch_elasticsearch_metrics(es_url: str, index_pattern: str) -> dict[str, float]:
    """
    Query ES for syslog-level error counts and total connection count
    within the last 5 minutes.
    """
    since = (timezone.now() - timedelta(minutes=5)).isoformat()

    error_query = {
        "size": 0,
        "query": {
            "bool": {
                "must": [
                    {"range": {"timestamp": {"gte": since}}},
                    {"terms": {"level": ["error", "critical", "alert", "emergency"]}},
                ]
            }
        },
    }

    connection_query = {
        "size": 0,
        "query": {
            "bool": {
                "must": [
                    {"range": {"timestamp": {"gte": since}}},
                ]
            }
        },
    }

    error_count = 0.0
    connection_count = 0.0

    try:
        resp = requests.post(
            f"{es_url}/{index_pattern}/_search",
            json=error_query,
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        resp.raise_for_status()
        error_count = float(resp.json().get("hits", {}).get("total", {}).get("value", 0))
    except Exception as exc:
        logger.warning("ES error-count query failed: %s", exc)

    try:
        resp = requests.post(
            f"{es_url}/{index_pattern}/_search",
            json=connection_query,
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        resp.raise_for_status()
        connection_count = float(resp.json().get("hits", {}).get("total", {}).get("value", 0))
    except Exception as exc:
        logger.warning("ES connection-count query failed: %s", exc)

    return {
        "error_count": error_count,
        "connection_count": connection_count,
    }


# ──────────────────────────────────────────────────────────────────────
# Feature assembly
# ──────────────────────────────────────────────────────────────────────

def assemble_feature_vector(
    prom_metrics: dict[str, float],
    es_metrics: dict[str, float],
) -> np.ndarray:
    """
    Combine Prometheus + ES metrics into a single feature vector
    matching FEATURE_NAMES order.
    """
    combined = {**prom_metrics, **es_metrics}
    vector = [combined.get(name, 0.0) for name in FEATURE_NAMES]
    return np.array([vector], dtype=np.float32)


# ──────────────────────────────────────────────────────────────────────
# Persist anomalies
# ──────────────────────────────────────────────────────────────────────

def save_anomalies(anomalies: list[dict], source_label: str) -> int:
    """Write anomaly dicts (from autoencoder.predict_anomalies) to the DB."""
    created = 0
    now = timezone.now()

    for a in anomalies:
        NetworkAnomaly.objects.create(
            timestamp=now,
            source_ip=None,
            service=source_label,
            feature=a["dominant_feature"],
            feature_value=a["dominant_feature_value"],
            reconstruction_error=a["reconstruction_error"],
            threshold=a["threshold"],
            severity=a["severity"],
            raw_payload=a.get("raw_values"),
        )
        created += 1

    if created:
        logger.info("Saved %d anomalies to the database.", created)
    return created


# ──────────────────────────────────────────────────────────────────────
# Management command
# ──────────────────────────────────────────────────────────────────────

class Command(BaseCommand):
    help = (
        "Pull metrics from Prometheus + Elasticsearch, run the autoencoder, "
        "and store detected anomalies."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--model-dir",
            type=str,
            default=getattr(settings, "ML_MODEL_DIR", "/app/ml_models/latest"),
            help="Path to the saved autoencoder directory",
        )
        parser.add_argument(
            "--prom-url",
            type=str,
            default=getattr(settings, "PROMETHEUS_URL", "http://prometheus:9090"),
            help="Prometheus base URL",
        )
        parser.add_argument(
            "--es-url",
            type=str,
            default=f"http://{settings.ELASTICSEARCH_HOST}:{settings.ELASTICSEARCH_PORT}",
            help="Elasticsearch base URL",
        )
        parser.add_argument(
            "--es-index",
            type=str,
            default=getattr(settings, "ELASTICSEARCH_INDEX_PREFIX", "netsentinel-events") + "-*",
            help="ES index pattern to query for syslog events",
        )
        parser.add_argument(
            "--loop",
            action="store_true",
            help="Run continuously instead of a single pass",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=30,
            help="Seconds between detection passes (requires --loop)",
        )
        parser.add_argument(
            "--source-label",
            type=str,
            default="network_monitor",
            help="Service label written to anomaly records",
        )

    def handle(self, *args, **options):
        model_dir = options["model_dir"]
        prom_url = options["prom_url"].rstrip("/")
        es_url = options["es_url"].rstrip("/")
        es_index = options["es_index"]
        loop = options["loop"]
        interval = options["interval"]
        source_label = options["source_label"]

        self.stdout.write(self.style.NOTICE(f"Loading model from {model_dir}"))
        try:
            autoencoder = NetworkAutoencoder.load(model_dir)
        except FileNotFoundError:
            self.stderr.write(self.style.ERROR(
                f"Model not found at {model_dir}. "
                "Train a model first with `python manage.py train_model`."
            ))
            return

        self.stdout.write(self.style.SUCCESS(
            f"Model loaded (threshold={autoencoder.threshold:.6f})"
        ))

        pass_number = 0
        while True:
            pass_number += 1
            self.stdout.write(f"\n{'─' * 60}")
            self.stdout.write(f"Detection pass #{pass_number}  "
                              f"@ {timezone.now():%Y-%m-%d %H:%M:%S UTC}")
            self.stdout.write(f"{'─' * 60}")

            # ── 1. Fetch metrics ─────────────────────────────────
            self.stdout.write("  Querying Prometheus …")
            prom_metrics = fetch_prometheus_metrics(prom_url)
            self.stdout.write(f"    → {prom_metrics}")

            self.stdout.write("  Querying Elasticsearch …")
            es_metrics = fetch_elasticsearch_metrics(es_url, es_index)
            self.stdout.write(f"    → {es_metrics}")

            # ── 2. Assemble feature vector ───────────────────────
            X = assemble_feature_vector(prom_metrics, es_metrics)
            self.stdout.write(f"  Feature vector: {X.tolist()}")

            # ── 3. Run autoencoder ───────────────────────────────
            anomalies = autoencoder.predict_anomalies(X)

            if anomalies:
                self.stdout.write(self.style.WARNING(
                    f"  ⚠ {len(anomalies)} anomaly(ies) detected!"
                ))
                for a in anomalies:
                    self.stdout.write(
                        f"    [{a['severity'].upper()}] "
                        f"{a['dominant_feature']}={a['dominant_feature_value']:.2f}  "
                        f"error={a['reconstruction_error']:.6f}"
                    )

                # ── 4. Persist ───────────────────────────────────
                saved = save_anomalies(anomalies, source_label)
                self.stdout.write(self.style.SUCCESS(
                    f"  Saved {saved} anomaly record(s) to DB."
                ))
            else:
                self.stdout.write(self.style.SUCCESS(
                    "  ✓ No anomalies — traffic looks normal."
                ))

            if not loop:
                break
            self.stdout.write(f"  Sleeping {interval}s …")
            time.sleep(interval)
