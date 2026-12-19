"""Pricing rules from data/starter/orders/domain.md, rule 2. Integer cents only."""

BULK_MIN_QUANTITY = 10
BULK_DISCOUNT_PERCENT = 10


def bulk_discount_cents(subtotal_cents: int) -> int:
    """10% of the line subtotal, rounded to the nearest cent, halves up."""
    return (subtotal_cents * BULK_DISCOUNT_PERCENT + 50) // 100


def price_line(quantity: int, unit_cents: int) -> dict:
    subtotal = quantity * unit_cents
    discount = bulk_discount_cents(subtotal) if quantity >= BULK_MIN_QUANTITY else 0
    return {
        "unit_cents": unit_cents,
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_total_cents": subtotal - discount,
    }
