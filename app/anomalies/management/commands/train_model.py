"""
Management command: train_model
────────────────────────────────
Trains (or retrains) the autoencoder on a CSV of *normal* network traffic,
then saves the model so `run_detection` can load it.

Usage
    python manage.py train_model --data /app/data/baseline.csv
    python manage.py train_model --data /app/data/baseline.csv --epochs 100
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from django.conf import settings
from django.core.management.base import BaseCommand

from ml_engine.autoencoder import FEATURE_NAMES, NetworkAutoencoder

logger = logging.getLogger("netsentinel.training")


class Command(BaseCommand):
    help = "Train the autoencoder on a CSV of baseline (normal) network traffic."

    def add_arguments(self, parser):
        parser.add_argument(
            "--data",
            type=str,
            required=True,
            help="Path to a CSV file with columns matching FEATURE_NAMES",
        )
        parser.add_argument(
            "--model-dir",
            type=str,
            default=getattr(settings, "ML_MODEL_DIR", "/app/ml_models/latest"),
            help="Directory to save the trained model",
        )
        parser.add_argument("--epochs", type=int, default=50)
        parser.add_argument("--batch-size", type=int, default=32)
        parser.add_argument(
            "--threshold-sigma",
            type=float,
            default=3.0,
            help="Std-dev multiplier for the anomaly threshold",
        )

    def handle(self, *args, **options):
        data_path = Path(options["data"])
        model_dir = Path(options["model_dir"])

        if not data_path.exists():
            self.stderr.write(self.style.ERROR(f"Data file not found: {data_path}"))
            return

        self.stdout.write(f"Loading training data from {data_path} …")
        df = pd.read_csv(data_path)

        missing = [c for c in FEATURE_NAMES if c not in df.columns]
        if missing:
            self.stderr.write(self.style.ERROR(
                f"CSV is missing columns: {missing}.  "
                f"Expected: {FEATURE_NAMES}"
            ))
            return

        X = df[FEATURE_NAMES].values.astype(np.float32)
        self.stdout.write(f"  Samples: {X.shape[0]}   Features: {X.shape[1]}")

        ae = NetworkAutoencoder(n_features=len(FEATURE_NAMES))
        self.stdout.write("Training autoencoder …")
        result = ae.train(
            X,
            epochs=options["epochs"],
            batch_size=options["batch_size"],
            threshold_sigma=options["threshold_sigma"],
        )

        self.stdout.write(self.style.SUCCESS(
            f"Training complete — "
            f"threshold={result['threshold']:.6f}  "
            f"mean_error={result['mean_error']:.6f}  "
            f"std_error={result['std_error']:.6f}"
        ))

        ae.save(model_dir)
        self.stdout.write(self.style.SUCCESS(f"Model saved to {model_dir}"))
