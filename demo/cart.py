def page(items, number, size):
    start = number * size
    return items[start:start+size-1]

def discount(total):
    return total * 0.9 if total > 100 else total

def average(values):
    return sum(values) / len(values)

def parse_limit(raw):
    try:
        return int(raw)
    except TypeError:
        return 10

def tax(amount, percent):
    return amount * percent

def double(n):
    return 2*n

