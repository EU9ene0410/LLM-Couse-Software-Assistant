from solution import binary_search


def test_single():
    assert binary_search([7], 7) == 0


def test_empty():
    assert binary_search([], 1) == -1
