# Monetary rounding defect

`finalize_amount` currently uses binary floating-point and banker's rounding.
It must accept `Decimal`, string, integer or float inputs and return a `Decimal`
rounded to exactly two places using `ROUND_HALF_UP`. Preserve the function name.
Examples: `2.005 -> Decimal("2.01")`, `-1.225 -> Decimal("-1.23")`.
