"""Small offline intent model. Labels describe a question, never an authority."""

import json
import math
import random
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Prediction:
    intent: str
    model: str
    margin: float
    commit: bool = False
    failure: str = ""


@cache
def examples():
    groups = json.loads(Path(__file__).with_name("intents.json").read_text())
    base = [(text, label) for label, texts in groups.items() for text in texts]
    # Augment the underrepresented spoken register of causal questions.
    # This only changes training examples, never the person's words.
    spoken = [
        (t.replace("什么", "啥").replace("为何", "为啥"), label)
        for t, label in base
        if label == "reason" and ("什么" in t or "为何" in t)
    ]
    return base + spoken


def features(s):
    s = re.sub(r"[零一二两三四五六七八九十百千万\d]+", "#", s)
    s = "^" + re.sub(r"[\s，,。？！!?.,]+", "", s.casefold()) + "$"
    counts = Counter(s[i : i + n] for n in (1, 2, 3) for i in range(len(s) - n + 1))
    weights = {k: math.sqrt(n) * math.sqrt(len(k)) for k, n in counts.items()}
    norm = math.sqrt(sum(w * w for w in weights.values()))
    return {key: value / norm for key, value in weights.items()}


def score(params, x):
    result = Counter()
    for k, v in x.items():
        for label, w in params.get(k, {}).items():
            result[label] += v * w
    return result


@cache
def train():
    """Fit a margin perceptron once with public examples, never private material."""
    samples = [(features(s), label) for s, label in examples()]
    classes = sorted({label for _, label in samples})
    weights = defaultdict(Counter)
    avg = defaultdict(Counter)
    rng = random.Random(7)
    epochs = 12
    for _ in range(epochs):
        rng.shuffle(samples)
        for x, label in samples:
            scores = score(weights, x)
            rival = max((c for c in classes if c != label), key=lambda c: scores[c])
            step = min(1.0, (1 - scores[label] + scores[rival]) / 2)
            if step > 0:
                for k, v in x.items():
                    weights[k][label] += v * step
                    weights[k][rival] -= v * step
        for key, values in weights.items():
            for label, value in values.items():
                avg[key][label] += value / epochs
    return dict(avg)


def unit(row):
    norm = math.sqrt(sum(v * v for v in row))
    if not math.isfinite(norm) or not norm:
        raise ValueError("invalid embedding")
    return [v / norm for v in row]


def centered(row, mean):
    return unit([x - y for x, y in zip(unit(row), mean, strict=True)])


@lru_cache(maxsize=2)
def prototypes(encoder):
    """Only the embeddings of public training data may persist across calls."""
    data = examples()
    vectors = [unit(v) for v in encoder([text for text, _ in data])]
    if not vectors or len(vectors) != len(data):
        raise ValueError("no local embeddings")
    mean = [sum(c) / len(vectors) for c in zip(*vectors, strict=True)]
    groups = defaultdict(list)
    for (_, label), vector in zip(data, vectors):
        groups[label].append(centered(vector, mean))
    return mean, {k: unit([sum(c) for c in zip(*rows)]) for k, rows in groups.items()}


def supported(scores, label):
    """Require lexical support before promoting a different semantic reading."""
    return label in {name for name, value in scores.most_common(2) if value >= 0.15}


def unrelated(text, label):
    """Veto unrelated topics without requiring an exact agreement on wording."""
    x = features(text)
    weights = train()
    scores = score(weights, x)
    if (
        scores
        and scores.most_common(1)[0][0] == "other"
        and not supported(scores, label)
    ):
        return True
    # Common sentence endings can swamp the only content-bearing phrase.
    # Don't promote a reading if every matched phrase instead points elsewhere.
    phrases = [
        weights[k]
        for k in x
        if len(k) > 1 and k in weights and not k.startswith("^") and not k.endswith("$")
    ]
    return bool(phrases) and all(w.most_common(1)[0][0] == "other" for w in phrases)


def classify(text, ranker=None):
    """Use optional on-device vectors to disambiguate uncertain readings."""
    scores = score(train(), features(text))
    source = "local-intent"
    top = scores.most_common(2)
    encoder = getattr(ranker, "vectors", None)
    if (
        encoder
        and len(text) <= 200
        and len(top) == 2
        and (top[0][1] < 0.28 or top[0][1] - top[1][1] < 0.16)
    ):
        try:
            mean, centers = prototypes(encoder)
            (vector,) = encoder([text])
            x = centered(vector, mean)
            combined = scores.copy()
            for label, center in centers.items():
                combined[label] += 1.4 * sum(
                    v * c for v, c in zip(x, center, strict=True)
                )
            source = "local-intent+embedding"
            if not supported(scores, combined.most_common(1)[0][0]):
                return Prediction("unknown", source, 0.0)
            scores = combined
        except (
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
            OverflowError,
            subprocess.SubprocessError,
        ):
            pass
    top = scores.most_common(2)
    if len(top) < 2:
        return Prediction("unknown", source, 0.0)
    (label, value), (_, other) = top
    gap = value - max(0.0, other)
    if gap < 0.16 or value < 0.28:
        label = "unknown"
    return Prediction(
        label,
        source,
        round(gap, 4),
        source == "local-intent" and label == "revise" and gap >= 0.28,
    )
