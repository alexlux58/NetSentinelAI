#!/usr/bin/env python3
"""
Generate a synthetic *normal* baseline CSV and (optionally) train the
autoencoder in one shot.

The CSV contains 2 000 rows of realistic-looking "healthy network" samples
with mild Gaussian noise — no anomalies.  The `train_model` management
command consumes this CSV.

Usage
─────
    # Generate CSV only
    python scripts/generate_baseline.py

    # Generate CSV + train the model (run inside the web container)
    python scripts/generate_baseline.py --train

    # Custom output path
    python scripts/generate_baseline.py -o /tmp/my_baseline.csv
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

FEATURE_NAMES = [
    "bytes_in",
    "bytes_out",
    "packets_in",
    "packets_out",
    "error_count",
    "connection_count",
]

# "Normal" traffic profile — mean and std per feature
NORMAL_PROFILE = {
    "bytes_in":          {"mean": 50_000, "std": 8_000},
    "bytes_out":         {"mean": 45_000, "std": 7_000},
    "packets_in":        {"mean": 400,    "std": 60},
    "packets_out":       {"mean": 380,    "std": 55},
    "error_count":       {"mean": 2,      "std": 1.5},
    "connection_count":  {"mean": 120,    "std": 20},
}


def generate_normal_samples(n: int = 2000, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    data = {}
    for feat in FEATURE_NAMES:
        profile = NORMAL_PROFILE[feat]
        values = rng.normal(profile["mean"], profile["std"], size=n)
        values = np.clip(values, 0, None)
        data[feat] = np.round(values, 2)
    return pd.DataFrame(data)


def main():
    parser = argparse.ArgumentParser(description="Generate baseline CSV for autoencoder training")
    parser.add_argument(
        "-o", "--output",
        type=str,
        default=str(Path(__file__).resolve().parent.parent / "app" / "data" / "baseline.csv"),
        help="Output CSV path",
    )
    parser.add_argument("-n", "--samples", type=int, default=2000, help="Number of samples")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument(
        "--train",
        action="store_true",
        help="Also train the autoencoder after generating the CSV",
    )
    parser.add_argument("--epochs", type=int, default=50, help="Training epochs (if --train)")
    args = parser.parse_args()

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    print(f"Generating {args.samples} normal-traffic samples …")
    df = generate_normal_samples(n=args.samples, seed=args.seed)
    df.to_csv(output, index=False)
    print(f"  Saved to {output}")
    print(f"  Shape: {df.shape}")
    print(f"  Preview:\n{df.describe().round(1)}\n")

    if args.train:
        manage_py = Path(__file__).resolve().parent.parent / "app" / "manage.py"
        cmd = [
            sys.executable, str(manage_py),
            "train_model",
            "--data", str(output),
            "--epochs", str(args.epochs),
        ]
        print(f"Training model:  {' '.join(cmd)}\n")
        subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
