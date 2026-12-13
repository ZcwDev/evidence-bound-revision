#!/usr/bin/env python3
"""Synthetic candidate numerical method B (illustrative only; uses conflicting default lambda)."""

import json

LEARNING_RATE = 0.01
REGULARIZATION_LAMBDA = 0.50  # Conflicts with paper regularization_lambda = 0.05
SEED = 42


def run_synthetic_method_b() -> dict:
    # Deterministic synthetic numerical calculation with over-regularized default
    rmse = round(0.24 + 0.12 * REGULARIZATION_LAMBDA, 4)
    r2 = round(0.92 - 0.14 * REGULARIZATION_LAMBDA, 4)
    return {
        "method_id": "synthetic_method_b",
        "learning_rate": LEARNING_RATE,
        "regularization_lambda": REGULARIZATION_LAMBDA,
        "seed": SEED,
        "rmse": rmse,
        "r2": r2,
    }


if __name__ == "__main__":
    print(json.dumps(run_synthetic_method_b(), indent=2))
