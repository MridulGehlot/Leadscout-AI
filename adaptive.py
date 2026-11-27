"""Small, transparent logistic model adapted from manually recorded outcomes."""

import json
import math
from typing import Any


def lead_features(lead: dict[str, Any]) -> list[float]:
    state = lead if "lead_score" in lead and isinstance(lead.get("lead_score"), dict) else {}
    score_data = state.get("lead_score", {})
    if not score_data:
        score_data = {"score": lead.get("lead_score")}
    evidence = state.get("evidence", [])
    verified_count = sum(bool(item.get("verified")) for item in evidence)
    return [
        1.0,
        float(score_data.get("score") or 0) / 100,
        float(score_data.get("confidence") or lead.get("confidence") or 0),
        min(len(state.get("buying_signals", [])), 5) / 5,
        min(verified_count, 5) / 5,
    ]


def probability(features: list[float], weights: list[float]) -> float:
    value = sum(feature * weight for feature, weight in zip(features, weights))
    return 1 / (1 + math.exp(-max(-30, min(30, value))))


def train_adaptive_model() -> dict:
    from database import get_training_examples, save_adaptive_model, update_adaptive_scores

    examples = get_training_examples()
    labels = [1.0 if row["outcome"] == "won" else 0.0 for row in examples]
    if len(examples) < 6 or len(set(labels)) < 2:
        return {
            "trained": False,
            "sample_count": len(examples),
            "message": "Add at least 6 won/lost outcomes with both result types before training.",
        }

    features = [
        lead_features(
            {
                **json.loads(row["state_json"] or "{}"),
                "lead_score": json.loads(row["state_json"] or "{}").get(
                    "lead_score",
                    {"score": row["lead_score"], "confidence": row["confidence"]},
                ),
                "confidence": row["confidence"],
            }
        )
        for row in examples
    ]
    weights = [0.0] * len(features[0])
    learning_rate = 0.2
    regularization = 0.01
    for _ in range(1200):
        gradients = [0.0] * len(weights)
        for vector, label in zip(features, labels):
            error = probability(vector, weights) - label
            for index, value in enumerate(vector):
                gradients[index] += error * value
        scale = 1 / len(examples)
        weights = [
            weight - learning_rate * (gradient * scale + regularization * weight)
            for weight, gradient in zip(weights, gradients)
        ]

    accuracy = sum(
        (probability(vector, weights) >= 0.5) == bool(label)
        for vector, label in zip(features, labels)
    ) / len(examples)
    save_adaptive_model(weights, len(examples), accuracy)
    update_adaptive_scores(weights)
    return {
        "trained": True,
        "sample_count": len(examples),
        "accuracy": round(accuracy, 3),
        "message": "Adaptive model trained and lead scores refreshed.",
    }
