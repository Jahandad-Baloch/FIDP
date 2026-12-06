# File: eval/src/fidp_eval/extractors.py
"""Seeded, deterministic extractors for extraction-accuracy benchmarking without network.

`oracle` semantics remain extractor=None in the runner. `noise` perturbs a controlled
fraction of string leaves so extraction_accuracy / wrong_value failures are measurable.
"""

from __future__ import annotations

import copy
import random
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from fidp_contracts.evaluation import EvalCase


def _mutate_string(s: str, rng: random.Random) -> str:
    digits = [i for i, ch in enumerate(s) if ch.isdigit()]
    if digits:
        i = rng.choice(digits)
        d = int(s[i])
        return s[:i] + str((d + rng.randint(1, 9)) % 10) + s[i + 1 :]
    letters = [i for i, ch in enumerate(s) if ch.isalpha()]
    if letters:
        i = rng.choice(letters)
        return s[:i] + chr(ord("a") + (ord(s[i].lower()) - ord("a") + 1) % 26) + s[i + 1 :]
    return s


def _walk(node: Any, rng: random.Random, rate: float) -> Any:
    if isinstance(node, dict):
        return {k: _walk(v, rng, rate) for k, v in node.items()}
    if isinstance(node, list):
        return [_walk(v, rng, rate) for v in node]
    if isinstance(node, str) and node and rng.random() < rate:
        return _mutate_string(node, rng)
    return node


def make_noise_extractor(rate: float, seed: int) -> Callable[[EvalCase, Path], dict[str, Any]]:
    def extract(case: EvalCase, pdf: Path) -> dict[str, Any]:
        rng = random.Random(seed ^ zlib.crc32(case.case_id.encode()))
        return cast(dict[str, Any], _walk(copy.deepcopy(case.truth.expected_extraction), rng, rate))

    return extract
