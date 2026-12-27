"""One name per ML framework.

The computer check records the installed package name ("torch"), while
designs and code use the framework name ("pytorch"). Comparing them as plain
text made the same framework look incompatible with itself.
"""

from __future__ import annotations

from typing import Any

_ALIASES = {
    "torch": "pytorch",
    "pytorch": "pytorch",
    "pt": "pytorch",
    "tensorflow": "tensorflow",
    "tf": "tensorflow",
    "keras": "tensorflow",
    "tf.keras": "tensorflow",
    "jax": "jax",
    "flax": "jax",
    "sklearn": "sklearn",
    "scikit-learn": "sklearn",
    "scikit_learn": "sklearn",
}


def normalize_framework(value: Any) -> str:
    """The canonical framework name, e.g. "torch" -> "pytorch"; "" when unknown or empty."""
    text = str(value or "").strip().lower()
    return _ALIASES.get(text, text)
