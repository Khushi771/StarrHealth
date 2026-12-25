"""Allocate proportional payments in paise, breaking equal remainders by bill order."""

from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from app.core.policy_rules import PAISE


def money(value):
    return Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def allocate(weights, target):
    total = sum(weights)
    if not total:
        return [money(0) for _ in weights]
    # When prorating room-related fees, only round the existing exact shares.
    shares = weights if target == total else [weight * money(target) / total for weight in weights]
    paid = [share.quantize(PAISE, rounding=ROUND_FLOOR) for share in shares]
    residual = int((money(target) - sum(paid)) / PAISE)
    order = sorted(range(len(shares)), key=lambda i: shares[i] - paid[i], reverse=True)
    for i in order[:residual]:
        paid[i] += PAISE
    return paid
