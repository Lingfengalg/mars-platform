"""Starter candidates ONLY. Replace the custom functions; no labels or scene IDs here."""
import numpy as np


def unpack(x, family):
    """One stack of Boolean H x W masks per view; preserve overlaps."""
    v, h, w = x["depth_mm"].shape
    raw = x[family + "_masks"]
    masks = np.unpackbits(raw, axis=1, count=h*w).reshape(-1, h, w).astype(bool)
    return [masks[x[family + "_views"] == i] for i in range(v)]


def top(scores, pool, budget):
    """Stable per-view pixel budget. Large score is preferred."""
    result = np.zeros_like(pool)
    for i, n in enumerate(budget):
        ix = np.flatnonzero(pool[i])
        order = np.argsort(-scores[i].ravel()[ix], kind="stable")
        result[i].flat[ix[order[:int(n)]]] = True
    return result


def custom_a(x):
    """Example: Boolean keep map; the calibration view is not scored."""
    return x["valid"] & ~x["veto"]


def custom_b(x):
    """Example: replace or refine masks. One Boolean N x H x W array per view."""
    return unpack(x, "S2")


def custom_d(x):
    """Confidence plus a 1.5-unit prior for the original foreground window.

    Extreme windows are left unchanged: if the window is under one third of the
    valid pixels it is too tight to trade away; if it covers over two thirds it
    is already broad. Otherwise take the top budget by confidence + window prior.
    The policy sees only valid pixels, confidence, and the original window;
    it never sees scene IDs or scoring labels. Budget is never exceeded.
    """
    valid = x["valid"]
    budget = x["available"].sum(axis=(1, 2))
    score = x["confidence"].astype(float) + 1.5 * x["available"]
    out = top(score, valid, budget)
    for i in range(len(valid)):
        ratio = budget[i] / max(int(valid[i].sum()), 1)
        if ratio < 1 / 3 or ratio > 2 / 3:
            out[i] = x["available"][i].copy()
    return out


def candidates(role, x):
    if role == "A":
        pool = x["valid"] & x["region"]
        n = np.ceil(pool.sum(axis=(1, 2)) * .95).astype(int)
        return {"all": x["valid"], "veto": x["valid"] & ~x["veto"],
                "confidence95": top(x["confidence"], pool, n),
                "custom": custom_a(x)}
    if role == "B":
        base = unpack(x, "S0")
        return {"S0": base, "S2": unpack(x, "S2"), "S3": unpack(x, "S3"),
                "S0_grid": [np.concatenate([a, b]) for a, b in zip(base, unpack(x, "grid"), strict=True)],
                "custom": custom_b(x)}
    if role == "D":
        budget = x["available"].sum(axis=(1, 2))
        return {"window": x["available"], "near": top(-x["depth_mm"], x["valid"], budget),
                "confidence": top(x["confidence"], x["valid"], budget), "custom": custom_d(x)}
    raise ValueError(role)
