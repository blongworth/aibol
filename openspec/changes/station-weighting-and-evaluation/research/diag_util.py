import statistics as st


def icc(groups):
    """One-way random-effects variance components on lists of values per group."""
    groups = [g for g in groups if len(g) >= 3]
    n = sum(len(g) for g in groups)
    k = len(groups)
    grand = sum(sum(g) for g in groups) / n
    ssb = sum(len(g) * (st.mean(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((x - st.mean(g)) ** 2 for x in g) for g in groups)
    msb, msw = ssb / (k - 1), ssw / (n - k)
    n0 = (n - sum(len(g) ** 2 for g in groups) / n) / (k - 1)
    var_b = max(0.0, (msb - msw) / n0)
    return var_b, msw, var_b / (var_b + msw), k, n


