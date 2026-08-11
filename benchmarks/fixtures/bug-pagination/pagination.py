def paginate(items, page: int, page_size: int) -> list:
    start = page * page_size
    return list(items[start:start + page_size])
