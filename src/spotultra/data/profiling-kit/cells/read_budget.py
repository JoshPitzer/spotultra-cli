def row_limit(budget, table, strategy):
    size = budget["sample_rows"]
    if strategy in ("sample", "capped") and (type(size) is not int or size <= 0):
        raise ValueError(message("invalid_sample_rows"))
    if strategy == "sample":
        if type(budget["sample_seed"]) is not int:
            raise ValueError(message("invalid_sample_seed"))
        known = table.get("row_count")
        if known is not None and known > 0:
            return min(size, known)
    return size
