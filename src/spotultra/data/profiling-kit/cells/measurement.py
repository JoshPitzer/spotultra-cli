def consistent_frequencies(values, population, nonnull, nulls):
    total = null_total = 0
    for value, count in values:
        if count is None or count <= 0:
            return False
        total += count
        if value is None:
            null_total += count
    return (population is None or 0 <= total <= population) and (nonnull is None or total - null_total <= nonnull) and (nulls is None or null_total <= nulls)
