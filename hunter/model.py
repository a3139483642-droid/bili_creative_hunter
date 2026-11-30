from __future__ import annotations

import hashlib
import math
import random
from typing import Any

import numpy as np

DIM = 48


def _hash_text(text: str, dim: int) -> np.ndarray:
    result = np.zeros(dim, dtype=float)
    clean = "".join(ch.lower() for ch in str(text or "") if not ch.isspace())
    grams = [clean[i:i + n] for n in (1, 2, 3) for i in range(max(0, len(clean) - n + 1))]
    for gram in grams:
        value = int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "little")
        result[value % dim] += 1.0 if (value >> 8) & 1 else -1.0
    norm = float(np.linalg.norm(result))
    return result / norm if norm else result


def preference_features(video: dict[str, Any]) -> np.ndarray:
    """Stable features used only for explicit user-feedback learning."""
    stat = video.get("stat") or {}
    views = max(float(stat.get("view", 0) or 0), 1.0)
    rates = [
        min(1.0, float(stat.get(key, 0) or 0) / views * scale)
        for key, scale in (("like", 5), ("coin", 20), ("favorite", 20), ("reply", 100), ("share", 100))
    ]
    sources = set(video.get("pool_sources") or [])
    numeric = np.array([
        1.0,
        min(1.0, math.log1p(views) / 16.0),
        min(1.0, max(0.0, float(video.get("duration", 0) or 0) / 45.0)),
        *rates,
        float("热门视频" in sources),
        float("AI生成与二次元" in sources),
        float("原神" in sources),
    ], dtype=float)
    text = _hash_text(str(video.get("title", "")), DIM - len(numeric))
    return np.concatenate((numeric, text))[:DIM]


class FeedbackPreferenceModel:
    """Bayesian linear preference model trained exclusively on user feedback."""

    def __init__(self, state: dict[str, Any] | None = None):
        if state and len(state.get("precision", [])) == DIM:
            self.precision = np.asarray(state["precision"], dtype=float)
            self.b = np.asarray(state["b"], dtype=float)
            self.feedback_count = int(state.get("feedback_count", 0))
        else:
            self.precision = np.eye(DIM, dtype=float) * 3.0
            self.b = np.zeros(DIM, dtype=float)
            self.feedback_count = 0

    def predict(self, video: dict[str, Any]) -> float:
        if self.feedback_count == 0:
            return 0.5
        mean = np.linalg.solve(self.precision, self.b)
        value = float(np.clip(mean @ preference_features(video), -8.0, 8.0))
        return 1.0 / (1.0 + math.exp(-value))

    def update(self, video: dict[str, Any], score: float) -> None:
        x = preference_features(video)
        target = min(1.0, max(0.0, float(score)))
        self.precision += np.outer(x, x)
        self.b += target * x
        self.feedback_count += 1

    def dump(self) -> dict[str, Any]:
        return {"precision": self.precision.tolist(), "b": self.b.tolist(), "feedback_count": self.feedback_count}


def _weighted_random_order(videos: list[dict[str, Any]], model: FeedbackPreferenceModel, rng: random.Random) -> list[dict[str, Any]]:
    keyed: list[tuple[float, dict[str, Any]]] = []
    for video in videos:
        preference = model.predict(video)
        weight = 0.35 + 1.30 * preference
        video["用户偏好预测"] = round(preference, 6)
        key = rng.random() ** (1.0 / max(weight, 1e-6))
        keyed.append((key, video))
    keyed.sort(key=lambda item: item[0], reverse=True)
    return [video for _, video in keyed]


def stratified_random_pool(videos: list[dict[str, Any]], target: int, rng: random.Random) -> list[dict[str, Any]]:
    """Random balanced pool; no cross-run or semantic deduplication."""
    domains = ("热门视频", "AI生成与二次元", "原神")
    quota = target // len(domains)
    chosen: list[dict[str, Any]] = []
    chosen_ids: set[str] = set()
    for domain in domains:
        options = [v for v in videos if domain in (v.get("pool_sources") or [])]
        rng.shuffle(options)
        for video in options[:quota]:
            if video["bvid"] not in chosen_ids:
                chosen.append(video)
                chosen_ids.add(video["bvid"])
    remaining = [v for v in videos if v["bvid"] not in chosen_ids]
    rng.shuffle(remaining)
    chosen.extend(remaining[:max(0, target - len(chosen))])
    rng.shuffle(chosen)
    return chosen[:target]


def random_analysis_order(videos: list[dict[str, Any]], model: FeedbackPreferenceModel, seed: int) -> list[dict[str, Any]]:
    """Interleave the three domains; feedback changes probability inside each domain only."""
    rng = random.Random(seed)
    domains = ["热门视频", "AI生成与二次元", "原神"]
    queues = {
        domain: _weighted_random_order(
            [video for video in videos if domain in (video.get("pool_sources") or [])], model, rng
        )
        for domain in domains
    }
    result: list[dict[str, Any]] = []
    used: set[str] = set()
    while any(queues.values()):
        active = [domain for domain in domains if queues[domain]]
        rng.shuffle(active)
        for domain in active:
            while queues[domain]:
                video = queues[domain].pop(0)
                if video["bvid"] not in used:
                    result.append(video)
                    used.add(video["bvid"])
                    break
    leftovers = [video for video in videos if video["bvid"] not in used]
    result.extend(_weighted_random_order(leftovers, model, rng))
    return result
