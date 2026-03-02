"""
Dense Autoencoder for network traffic anomaly detection.

Architecture
────────────
  Input (n_features)
    → Dense 64  (ReLU)
    → Dense 32  (ReLU)
    → Dense 16  (ReLU)          ← bottleneck
    → Dense 32  (ReLU)
    → Dense 64  (ReLU)
    → Dense n_features (sigmoid) ← reconstruction

Training learns to reconstruct *normal* traffic.  At inference time a
high reconstruction error (MSE between input and output) signals that
the sample deviates from the learned baseline → anomaly.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

# Feature names expected by the model — order matters.
FEATURE_NAMES = [
    "bytes_in",
    "bytes_out",
    "packets_in",
    "packets_out",
    "error_count",
    "connection_count",
]

NUM_FEATURES = len(FEATURE_NAMES)


def _build_autoencoder(n_features: int, learning_rate: float = 1e-3):
    """Construct and compile the symmetric dense autoencoder."""
    import tensorflow as tf

    encoder = tf.keras.Sequential([
        tf.keras.layers.InputLayer(shape=(n_features,)),
        tf.keras.layers.Dense(64, activation="relu"),
        tf.keras.layers.Dense(32, activation="relu"),
        tf.keras.layers.Dense(16, activation="relu"),
    ], name="encoder")

    decoder = tf.keras.Sequential([
        tf.keras.layers.InputLayer(shape=(16,)),
        tf.keras.layers.Dense(32, activation="relu"),
        tf.keras.layers.Dense(64, activation="relu"),
        tf.keras.layers.Dense(n_features, activation="sigmoid"),
    ], name="decoder")

    inputs = tf.keras.Input(shape=(n_features,))
    encoded = encoder(inputs)
    decoded = decoder(encoded)
    autoencoder = tf.keras.Model(inputs, decoded, name="network_autoencoder")

    autoencoder.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=learning_rate),
        loss="mse",
    )
    return autoencoder


class NetworkAutoencoder:
    """
    High-level wrapper around the TensorFlow autoencoder.

    Typical lifecycle
    ─────────────────
        ae = NetworkAutoencoder()
        ae.train(X_normal)          # fit on baseline traffic
        ae.save("/models/v1")       # persist weights + normalisation params
        ae = NetworkAutoencoder.load("/models/v1")  # restore later
        results = ae.predict_anomalies(X_new)       # score new samples
    """

    def __init__(
        self,
        n_features: int = NUM_FEATURES,
        threshold: Optional[float] = None,
        learning_rate: float = 1e-3,
    ):
        self.n_features = n_features
        self.learning_rate = learning_rate
        self.model = _build_autoencoder(n_features, learning_rate)

        # Normalisation parameters (fitted during training)
        self._mean: Optional[np.ndarray] = None
        self._std: Optional[np.ndarray] = None

        # Anomaly threshold (auto-set at end of training if not provided)
        self.threshold = threshold

        # Training-set reconstruction errors (used to derive threshold)
        self._train_errors: Optional[np.ndarray] = None

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------

    def train(
        self,
        X: np.ndarray,
        *,
        epochs: int = 50,
        batch_size: int = 32,
        validation_split: float = 0.1,
        threshold_sigma: float = 3.0,
    ) -> dict:
        """
        Fit on *normal* traffic samples.

        Parameters
        ----------
        X                : (n_samples, n_features) raw feature matrix
        epochs           : training epochs
        batch_size       : mini-batch size
        validation_split : fraction held out for validation
        threshold_sigma  : number of standard deviations above the mean
                           training error to set as the anomaly threshold

        Returns
        -------
        dict with keys: history, threshold, mean_error, std_error
        """
        X = np.asarray(X, dtype=np.float32)
        assert X.ndim == 2 and X.shape[1] == self.n_features, (
            f"Expected shape (*, {self.n_features}), got {X.shape}"
        )

        # Fit normalisation on the training set
        self._mean = X.mean(axis=0)
        self._std = X.std(axis=0) + 1e-8  # avoid division by zero
        X_norm = (X - self._mean) / self._std

        # Scale to [0, 1] per-feature for the sigmoid output layer
        self._min = X_norm.min(axis=0)
        self._max = X_norm.max(axis=0) + 1e-8
        X_scaled = (X_norm - self._min) / (self._max - self._min)

        history = self.model.fit(
            X_scaled, X_scaled,
            epochs=epochs,
            batch_size=batch_size,
            validation_split=validation_split,
            shuffle=True,
            verbose=1,
        )

        # Compute reconstruction errors on full training set
        reconstructed = self.model.predict(X_scaled, verbose=0)
        self._train_errors = np.mean((X_scaled - reconstructed) ** 2, axis=1)

        mean_err = float(self._train_errors.mean())
        std_err = float(self._train_errors.std())
        self.threshold = mean_err + threshold_sigma * std_err

        logger.info(
            "Training complete — mean_error=%.6f  std=%.6f  threshold=%.6f",
            mean_err, std_err, self.threshold,
        )

        return {
            "history": history.history,
            "threshold": self.threshold,
            "mean_error": mean_err,
            "std_error": std_err,
        }

    # ------------------------------------------------------------------
    # Prediction / Scoring
    # ------------------------------------------------------------------

    def _normalise(self, X: np.ndarray) -> np.ndarray:
        """Apply the same z-score + min-max pipeline used during training."""
        X_norm = (X - self._mean) / self._std
        return (X_norm - self._min) / (self._max - self._min)

    def reconstruction_errors(self, X: np.ndarray) -> np.ndarray:
        """Return per-sample MSE between input and reconstruction."""
        X = np.asarray(X, dtype=np.float32)
        X_scaled = self._normalise(X)
        reconstructed = self.model.predict(X_scaled, verbose=0)
        return np.mean((X_scaled - reconstructed) ** 2, axis=1)

    def predict_anomalies(
        self,
        X: np.ndarray,
        threshold: Optional[float] = None,
    ) -> list[dict]:
        """
        Score samples and return anomaly records for those above threshold.

        Returns a list of dicts (one per anomalous sample) with:
            index, reconstruction_error, is_anomaly, severity,
            feature_contributions (per-feature squared error)
        """
        if self._mean is None:
            raise RuntimeError("Model has not been trained or loaded yet.")

        X = np.asarray(X, dtype=np.float32)
        thr = threshold or self.threshold
        if thr is None:
            raise RuntimeError("No threshold set — train the model first.")

        X_scaled = self._normalise(X)
        reconstructed = self.model.predict(X_scaled, verbose=0)
        per_feature_err = (X_scaled - reconstructed) ** 2
        sample_errors = per_feature_err.mean(axis=1)

        results = []
        for i, err in enumerate(sample_errors):
            if err <= thr:
                continue

            # Identify which feature contributed most to the error
            contrib = per_feature_err[i]
            worst_idx = int(np.argmax(contrib))
            feature_name = (
                FEATURE_NAMES[worst_idx]
                if worst_idx < len(FEATURE_NAMES)
                else f"feature_{worst_idx}"
            )

            severity = self._error_to_severity(float(err), thr)

            results.append({
                "index": i,
                "reconstruction_error": float(err),
                "threshold": float(thr),
                "is_anomaly": True,
                "severity": severity,
                "dominant_feature": feature_name,
                "dominant_feature_value": float(X[i, worst_idx]),
                "feature_contributions": {
                    (FEATURE_NAMES[j] if j < len(FEATURE_NAMES) else f"feature_{j}"): float(contrib[j])
                    for j in range(len(contrib))
                },
                "raw_values": {
                    (FEATURE_NAMES[j] if j < len(FEATURE_NAMES) else f"feature_{j}"): float(X[i, j])
                    for j in range(X.shape[1])
                },
            })

        logger.info(
            "Scored %d samples — %d anomalies (threshold=%.6f)",
            len(X), len(results), thr,
        )
        return results

    @staticmethod
    def _error_to_severity(error: float, threshold: float) -> str:
        ratio = error / threshold if threshold > 0 else 0
        if ratio >= 5.0:
            return "critical"
        if ratio >= 3.0:
            return "high"
        if ratio >= 1.5:
            return "medium"
        return "low"

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, directory: str | Path) -> None:
        """Save model weights and normalisation parameters to *directory*."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)

        self.model.save(directory / "autoencoder_model.keras")

        meta = {
            "n_features": self.n_features,
            "learning_rate": self.learning_rate,
            "threshold": self.threshold,
            "mean": self._mean.tolist() if self._mean is not None else None,
            "std": self._std.tolist() if self._std is not None else None,
            "min": self._min.tolist() if self._min is not None else None,
            "max": self._max.tolist() if self._max is not None else None,
        }
        (directory / "meta.json").write_text(json.dumps(meta, indent=2))
        logger.info("Model saved to %s", directory)

    @classmethod
    def load(cls, directory: str | Path) -> "NetworkAutoencoder":
        """Restore a previously saved model from *directory*."""
        import tensorflow as tf

        directory = Path(directory)
        meta = json.loads((directory / "meta.json").read_text())

        instance = cls(
            n_features=meta["n_features"],
            threshold=meta.get("threshold"),
            learning_rate=meta.get("learning_rate", 1e-3),
        )
        instance.model = tf.keras.models.load_model(
            directory / "autoencoder_model.keras"
        )
        if meta.get("mean") is not None:
            instance._mean = np.array(meta["mean"], dtype=np.float32)
            instance._std = np.array(meta["std"], dtype=np.float32)
            instance._min = np.array(meta["min"], dtype=np.float32)
            instance._max = np.array(meta["max"], dtype=np.float32)

        logger.info(
            "Model loaded from %s (threshold=%.6f)",
            directory,
            instance.threshold or 0,
        )
        return instance
