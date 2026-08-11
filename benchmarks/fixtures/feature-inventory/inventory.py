class Inventory:
    def __init__(self, stock: dict[str, int]):
        self._stock = dict(stock)

    def available(self, sku: str) -> int:
        return self._stock.get(sku, 0)

    def reserve(self, sku: str, quantity: int) -> int:
        if quantity <= 0 or sku not in self._stock or self._stock[sku] < quantity:
            raise ValueError("cannot reserve")
        self._stock[sku] -= quantity
        return self._stock[sku]
