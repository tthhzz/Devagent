# Tax calculation

Add `calculate_total(items, *, tax_rate=Decimal("0"))` to `billing.py`.

- `items` contains `LineItem(unit_price: Decimal, quantity: int)`.
- Reject negative prices, quantities below 1, and negative tax rates with `ValueError`.
- Compute subtotal, then tax: `subtotal * (1 + tax_rate)`.
- Return a `Decimal` rounded to two places with `ROUND_HALF_UP`.
- Preserve the existing `subtotal` API.
