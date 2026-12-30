"""Fill the shop with made-up orders."""


def make_orders(count: int) -> list[dict]:
    return [make_order(number) for number in range(count)]


def make_order(number: int) -> dict:
    return {"id": number, "total": number * 10}
