def test_stats():
    from scripts.load_pg15 import stats

    assert stats(range(1, 101)) == dict(p50=50, p95=95, p99=99, max=100)
    assert stats([]) == {}
