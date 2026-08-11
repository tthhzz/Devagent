# Pagination boundary defects

Fix `paginate(items, page, page_size)`.

- Pages are one-based.
- `page` and `page_size` must be integers (booleans are invalid) and at least 1; otherwise raise `ValueError`.
- Return the requested slice as a new list.
- Pages beyond the end return an empty list.
- Do not mutate the input sequence.
