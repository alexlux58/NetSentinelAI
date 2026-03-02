#!/usr/bin/env python3
"""
Mock Traffic Generator for NetSentinelAI
─────────────────────────────────────────
Simulates network telemetry and pushes it into the observability stack
so the full pipeline can be tested without real traffic.

What it does
────────────
1. Pushes gauge metrics to **Prometheus Pushgateway** every N seconds,
   mimicking node_exporter network counters.
2. Pushes mock **syslog events** to **Elasticsearch**, with configurable
   error ratios.
3. Every K cycles, injects a **traffic spike** (anomaly) — a massive
   deviation from baseline — into both Prometheus and ES simultaneously.
4. Optionally hits the Django REST API to inject anomaly records
   directly (--inject-api mode for rapid Grafana testing).

Usage
─────
    # Normal run against the Docker stack (from your laptop or inside Docker)
    python scripts/mock_traffic_gen.py

    # Custom endpoints
    python scripts/mock_traffic_gen.py \\
        --pushgw http://localhost:9091 \\
        --es     http://localhost:9200 \\
        --api    http://localhost:8000

    # Fast mode for demo (2-second interval, spike every 5 cycles)
    python scripts/mock_traffic_gen.py --interval 2 --spike-every 5

    # Just generate API anomalies for Grafana testing (no Prom/ES needed)
    python scripts/mock_traffic_gen.py --inject-api --api http://localhost:8000
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import datetime, timezone

import requests

# ──────────────────────────────────────────────────────────────────────
# Normal traffic profile (mirrors generate_baseline.py)
# ──────────────────────────────────────────────────────────────────────

NORMAL = {
    "bytes_in":         {"mean": 50_000, "std": 8_000},
    "bytes_out":        {"mean": 45_000, "std": 7_000},
    "packets_in":       {"mean": 400,    "std": 60},
    "packets_out":      {"mean": 380,    "std": 55},
    "error_count":      {"mean": 2,      "std": 1.5},
    "connection_count": {"mean": 120,    "std": 20},
}

SPIKE_MULTIPLIER = {
    "bytes_in":         10,
    "bytes_out":        8,
    "packets_in":       7,
    "packets_out":      6,
    "error_count":      50,
    "connection_count":  5,
}

SYSLOG_SERVICES = ["nginx", "sshd", "dns", "app-backend", "firewall", "cron"]
SYSLOG_LEVELS_NORMAL = ["info", "info", "info", "info", "debug", "notice", "warning"]
SYSLOG_LEVELS_SPIKE = ["error", "critical", "alert", "emergency", "error", "error"]

FAKE_IPS = [f"10.0.1.{i}" for i in range(10, 60)]


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ──────────────────────────────────────────────────────────────────────
# Prometheus Pushgateway
# ──────────────────────────────────────────────────────────────────────

def push_to_prometheus(pushgw_url: str, metrics: dict, is_spike: bool):
    """Push gauge metrics in Prometheus text exposition format."""
    job = "mock_network"
    instance = "mock-host:9100"

    prom_names = {
        "bytes_in":         "node_network_receive_bytes_total",
        "bytes_out":        "node_network_transmit_bytes_total",
        "packets_in":       "node_network_receive_packets_total",
        "packets_out":      "node_network_transmit_packets_total",
        "error_count":      "node_network_errors_total",
        "connection_count": "node_network_connections",
    }

    lines = []
    for feat, prom_name in prom_names.items():
        val = metrics.get(feat, 0)
        lines.append(
            f'{prom_name}{{device="eth0",instance="{instance}"}} {val}'
        )

    payload = "\n".join(lines) + "\n"
    url = f"{pushgw_url}/metrics/job/{job}/instance/{instance}"

    try:
        resp = requests.put(url, data=payload, timeout=5)
        tag = "SPIKE" if is_spike else "OK"
        print(f"  [Prometheus] {tag} → {resp.status_code}")
    except Exception as exc:
        print(f"  [Prometheus] FAILED: {exc}")


# ──────────────────────────────────────────────────────────────────────
# Elasticsearch syslog events
# ──────────────────────────────────────────────────────────────────────

def push_to_elasticsearch(
    es_url: str,
    index_prefix: str,
    count: int,
    is_spike: bool,
):
    """Bulk-index mock syslog docs into Elasticsearch."""
    date_suffix = datetime.now(timezone.utc).strftime("%Y.%m.%d")
    index = f"{index_prefix}-{date_suffix}"

    bulk_body = ""
    for _ in range(count):
        level = random.choice(SYSLOG_LEVELS_SPIKE if is_spike else SYSLOG_LEVELS_NORMAL)
        service = random.choice(SYSLOG_SERVICES)
        source_ip = random.choice(FAKE_IPS)

        if is_spike and level in ("error", "critical", "alert", "emergency"):
            message = (
                f"{service}: ANOMALY — unusual traffic pattern detected from "
                f"{source_ip}, possible {random.choice(['DDoS', 'port-scan', 'brute-force', 'exfiltration'])}"
            )
        else:
            message = f"{service}: routine check from {source_ip} — status nominal"

        doc = {
            "timestamp": _now_iso(),
            "level": level,
            "service": service,
            "source_ip": source_ip,
            "message": message,
        }

        bulk_body += json.dumps({"index": {"_index": index}}) + "\n"
        bulk_body += json.dumps(doc) + "\n"

    try:
        resp = requests.post(
            f"{es_url}/_bulk",
            data=bulk_body,
            headers={"Content-Type": "application/x-ndjson"},
            timeout=10,
        )
        tag = "SPIKE" if is_spike else "OK"
        errors = resp.json().get("errors", False)
        status = "with errors" if errors else "clean"
        print(f"  [Elasticsearch] {tag} → {count} docs indexed ({status})")
    except Exception as exc:
        print(f"  [Elasticsearch] FAILED: {exc}")


# ──────────────────────────────────────────────────────────────────────
# Django API anomaly injection
# ──────────────────────────────────────────────────────────────────────

def inject_anomaly_via_api(api_url: str, metrics: dict):
    """POST an anomaly record directly to the Django REST API."""
    features = ["bytes_in", "bytes_out", "packets_in", "packets_out", "error_count"]
    feat = random.choice(features)
    error_score = round(random.uniform(0.3, 2.5), 4)
    severity_map = {0.3: "medium", 0.5: "high", 1.0: "critical"}
    severity = "low"
    for threshold_val, sev in sorted(severity_map.items()):
        if error_score >= threshold_val:
            severity = sev

    payload = {
        "timestamp": _now_iso(),
        "source_ip": random.choice(FAKE_IPS),
        "service": random.choice(SYSLOG_SERVICES),
        "feature": feat,
        "feature_value": metrics.get(feat, 0),
        "reconstruction_error": error_score,
        "threshold": 0.15,
        "severity": severity,
        "raw_payload": metrics,
    }

    try:
        resp = requests.post(
            f"{api_url}/api/anomalies/",
            json=payload,
            timeout=5,
        )
        print(f"  [Django API] → {resp.status_code} — "
              f"[{severity.upper()}] {feat}={metrics.get(feat, 0):.0f} "
              f"err={error_score}")
    except Exception as exc:
        print(f"  [Django API] FAILED: {exc}")


# ──────────────────────────────────────────────────────────────────────
# Metric generation
# ──────────────────────────────────────────────────────────────────────

def generate_metrics(is_spike: bool) -> dict:
    """Generate a single set of metric values."""
    metrics = {}
    for feat, profile in NORMAL.items():
        if is_spike:
            val = profile["mean"] * SPIKE_MULTIPLIER[feat]
            val += random.gauss(0, profile["std"] * 2)
        else:
            val = random.gauss(profile["mean"], profile["std"])
        metrics[feat] = round(max(0, val), 2)
    return metrics


# ──────────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Mock traffic generator for NetSentinelAI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--pushgw", default="http://localhost:9091", help="Pushgateway URL")
    parser.add_argument("--es", default="http://localhost:9200", help="Elasticsearch URL")
    parser.add_argument("--api", default="http://localhost:8000", help="Django API URL")
    parser.add_argument("--es-index", default="netsentinel-events", help="ES index prefix")
    parser.add_argument("--interval", type=int, default=10, help="Seconds between pushes")
    parser.add_argument("--spike-every", type=int, default=15, help="Inject spike every N cycles")
    parser.add_argument("--es-docs", type=int, default=5, help="Syslog docs per normal cycle")
    parser.add_argument("--es-docs-spike", type=int, default=30, help="Syslog docs during spike")
    parser.add_argument("--cycles", type=int, default=0, help="Stop after N cycles (0 = forever)")
    parser.add_argument(
        "--inject-api",
        action="store_true",
        help="Also POST anomalies to the Django REST API during spikes",
    )
    parser.add_argument(
        "--skip-prom",
        action="store_true",
        help="Skip Prometheus pushes (useful if Pushgateway is not running)",
    )
    parser.add_argument(
        "--skip-es",
        action="store_true",
        help="Skip Elasticsearch pushes",
    )
    args = parser.parse_args()

    print("=" * 64)
    print("  NetSentinelAI — Mock Traffic Generator")
    print("=" * 64)
    print(f"  Pushgateway : {args.pushgw}{'  (SKIPPED)' if args.skip_prom else ''}")
    print(f"  Elasticsearch: {args.es}{'  (SKIPPED)' if args.skip_es else ''}")
    print(f"  Django API  : {args.api}")
    print(f"  Interval    : {args.interval}s")
    print(f"  Spike every : {args.spike_every} cycles")
    print(f"  Inject API  : {args.inject_api}")
    print("=" * 64)

    cycle = 0
    try:
        while True:
            cycle += 1
            is_spike = (cycle % args.spike_every == 0)
            metrics = generate_metrics(is_spike)

            marker = ">>> SPIKE <<<" if is_spike else "normal"
            print(f"\n[Cycle {cycle:>4}] {_now_iso()}  ({marker})")
            print(f"  Metrics: { {k: f'{v:.0f}' for k, v in metrics.items()} }")

            if not args.skip_prom:
                push_to_prometheus(args.pushgw, metrics, is_spike)

            if not args.skip_es:
                doc_count = args.es_docs_spike if is_spike else args.es_docs
                push_to_elasticsearch(args.es, args.es_index, doc_count, is_spike)

            if args.inject_api and is_spike:
                inject_anomaly_via_api(args.api, metrics)

            if args.cycles and cycle >= args.cycles:
                print(f"\nReached {args.cycles} cycles — stopping.")
                break

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print(f"\nStopped after {cycle} cycles.")


if __name__ == "__main__":
    main()
