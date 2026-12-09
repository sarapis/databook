"""Classifier metrics BY COUNT AND BY VALUE (Group H, 2026-10-20).

⚠⚠ WHY VALUE. The published accuracy (95.8%) counted every contract once. The errors
the Digital Services audit confirmed sit in the MIDDLE of the value range — a $82.0M
surge-staffing contract and a $5K projector weigh the same in a count — so a classifier
can score well by count while the totals readers see are wrong by hundreds of millions.
Every score now reports both, and a precision by value is what says how much of the
technology total is not technology.

Dependency-free: tests load it by path (conftest mocks `modules`).
"""


def metrics(pairs, values=None):
    """(label, predicted) booleans, with an optional parallel list of values.

    Returns accuracy and confusion counts, precision and recall on the POSITIVE class
    by count, and — when values are given — the same two by value:
      precision_value = value of true positives / value of everything predicted positive
      recall_value    = value of true positives / value of everything labelled positive
    ⚠ Accuracy alone is useless on a population that is ~92% negative: a model that
    answers "no" to everything scores 92%."""
    pairs = list(pairs)
    vals = [float(v or 0) for v in values] if values is not None else [0.0] * len(pairs)
    assert len(vals) == len(pairs), "one value per pair"
    tp = tn = fp = fn = 0
    vtp = vfp = vfn = 0.0
    for (a, b), v in zip(pairs, vals):
        if a and b:
            tp += 1
            vtp += v
        elif not a and not b:
            tn += 1
        elif not a and b:
            fp += 1
            vfp += v
        else:
            fn += 1
            vfn += v
    n = len(pairs)
    out = {
        "n": n,
        "accuracy": (tp + tn) / n if n else 0,
        "precision": tp / (tp + fp) if (tp + fp) else None,
        "recall": tp / (tp + fn) if (tp + fn) else None,
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "value_tp": vtp, "value_fp": vfp, "value_fn": vfn,
        "precision_value": None, "recall_value": None,
    }
    if values is not None:
        out["precision_value"] = vtp / (vtp + vfp) if (vtp + vfp) else None
        out["recall_value"] = vtp / (vtp + vfn) if (vtp + vfn) else None
    return out


def _pct(x):
    return f"{x:.1%}" if x is not None else "  n/a"


def fmt(m):
    """One line by count, and — when the metrics carry values — one by value."""
    line = (f"acc {m['accuracy']:6.1%}  prec {_pct(m['precision']):>6}  rec {_pct(m['recall']):>6}   "
            f"(tp {m['tp']:>3} tn {m['tn']:>3} fp {m['fp']:>3} fn {m['fn']:>3})")
    if m.get("precision_value") is not None or m.get("recall_value") is not None:
        line += (f"\n{'':40}BY VALUE: prec {_pct(m['precision_value']):>6}  rec {_pct(m['recall_value']):>6}   "
                 f"(fp ${m['value_fp'] / 1e6:,.1f}M of ${(m['value_tp'] + m['value_fp']) / 1e6:,.1f}M predicted positive; "
                 f"fn ${m['value_fn'] / 1e6:,.1f}M)")
    return line
