from decimal import Decimal


def finalize_amount(value) -> Decimal:
    return Decimal(str(round(float(value), 2)))
