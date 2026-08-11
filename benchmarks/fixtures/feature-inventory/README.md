# Atomic inventory reservation

Extend `Inventory` with `reserve_batch(requests: dict[str, int]) -> dict[str, int]`.

- Validate every requested quantity is a positive integer.
- Unknown SKUs and insufficient stock raise `ValueError`.
- The operation is atomic: when any request is invalid, no stock changes.
- On success, subtract all quantities and return a new mapping of each requested SKU to its remaining stock.
- Preserve `available` and `reserve` behavior.
