"""Shared domain validation helpers."""

from __future__ import annotations

import math
from collections.abc import Iterable


class ValidationError(ValueError):
    """Raised when a domain invariant or numeric constraint is violated."""


def ensure_finite(value: float, name: str) -> float:
    """Ensure ``value`` is a finite real number."""
    if not math.isfinite(value):
        raise ValidationError(f"{name} must be finite, got {value!r}")
    return float(value)


def ensure_probability(value: float, name: str) -> float:
    """Ensure ``value`` is in ``[0.0, 1.0]``."""
    val = ensure_finite(value, name)
    if val < 0.0 or val > 1.0:
        raise ValidationError(f"{name} must be in [0.0, 1.0], got {val}")
    return val


def ensure_non_negative(value: float, name: str) -> float:
    """Ensure ``value`` is finite and ``>= 0``."""
    val = ensure_finite(value, name)
    if val < 0.0:
        raise ValidationError(f"{name} must be >= 0, got {val}")
    return val


def ensure_positive(value: float, name: str) -> float:
    """Ensure ``value`` is finite and ``> 0``."""
    val = ensure_finite(value, name)
    if val <= 0.0:
        raise ValidationError(f"{name} must be > 0, got {val}")
    return val


def ensure_unique_ids(ids: Iterable[str], label: str = "id") -> list[str]:
    """Verify all identifiers are non-empty and unique."""
    seen: set[str] = set()
    result: list[str] = []
    for item in ids:
        if not item or not isinstance(item, str):
            raise ValidationError(f"{label} must be a non-empty string, got {item!r}")
        if item in seen:
            raise ValidationError(f"Duplicate {label}: {item!r}")
        seen.add(item)
        result.append(item)
    return result

