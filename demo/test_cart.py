import cart

def test_cart():
    assert cart.discount(50) == 50
    assert cart.average([1, 3]) == 2
    assert cart.parse_limit("3") == 3
    assert cart.tax(0, 10) == 0
    assert cart.double(5) == 10

