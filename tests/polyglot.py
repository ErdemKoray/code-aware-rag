"""The small repository of many languages under fixtures/polyglot, and what is in it.

DEFINITIONS and CALLS were written by hand from the files, before there was a chunker for them, so
they do not share the mistakes of the code they check. A definition runs from the comments and
attributes directly above it to its last line.
"""

from pathlib import Path

ROOT = Path(__file__).parent / "fixtures" / "polyglot"

# path -> (kind, qualified name, first line, last line)
DEFINITIONS: dict[str, set[tuple[str, str, int, int]]] = {
    "api/Program.cs": set(),
    "api/Controllers/OrdersController.cs": {
        ("class", "OrdersController", 6, 30),
        ("method", "OrdersController.OrdersController", 13, 16),
        ("method", "OrdersController.Find", 18, 24),
        ("method", "OrdersController.Create", 26, 27),
    },
    "api/Services/OrderService.cs": {
        ("class", "Order", 3, 3),
        ("enum", "OrderState", 5, 9),
        ("interface", "IOrderService", 11, 15),
        ("class", "OrderService", 17, 37),
        ("method", "OrderService.Load", 21, 21),
        ("method", "OrderService.Save", 23, 28),
        ("method", "OrderService.Check", 30, 36),
        ("struct", "Money", 39, 42),
    },
    "web/src/api.ts": {
        ("interface", "Page", 5, 8),
        ("interface", "OrderId", 10, 10),
        ("enum", "Mode", 12, 15),
        ("function", "loadOrder", 17, 21),
        ("function", "parse", 23, 25),
        ("function", "saveOrder", 27, 30),
        ("function", "encode", 32, 32),
        ("class", "Client", 34, 45),
        ("method", "Client.constructor", 37, 37),
        ("method", "Client.get", 39, 42),
    },
    "web/src/App.tsx": {
        ("interface", "Props", 4, 4),
        ("function", "OrderCard", 6, 14),
        ("function", "Panel", 16, 21),
        ("function", "App", 23, 25),
    },
    "web/src/format.js": {
        ("function", "formatMoney", 5, 7),
        ("function", "round", 9, 11),
        ("class", "Cart", 13, 28),
        ("method", "Cart.add", 16, 19),
        ("method", "Cart.total", 21, 23),
        ("method", "Cart.clear", 25, 27),
    },
    "billing/src/main/java/shop/Invoice.java": {
        ("class", "Invoice", 5, 29),
        ("method", "Invoice.Invoice", 11, 13),
        ("method", "Invoice.total", 15, 22),
        ("class", "Invoice.Builder", 24, 28),
        ("method", "Invoice.Builder.build", 25, 27),
        ("interface", "Priced", 31, 33),
        ("enum", "Rate", 35, 43),
        ("method", "Rate.Rate", 40, 42),
    },
    "billing/src/main/java/shop/Taxes.java": {
        ("class", "Tax", 3, 3),
        ("class", "Taxes", 5, 9),
        ("method", "Taxes.withTax", 6, 8),
    },
    "gateway/main.go": {
        ("struct", "Proxy", 7, 10),
        ("interface", "Handler", 12, 14),
        ("method", "Proxy.Handle", 16, 19),
        ("function", "forward", 21, 23),
        ("function", "main", 25, 28),
    },
    "pricing/src/lib.rs": {
        ("struct", "Price", 3, 7),
        ("enum", "Discount", 9, 12),
        ("interface", "Priced", 14, 20),
        ("method", "Priced.is_free", 17, 19),
        ("method", "Price.new", 23, 25),
        ("method", "Price.discounted", 27, 31),
        ("method", "Price.fmt", 35, 37),
        ("function", "apply", 40, 45),
        ("function", "tests.free_stays_free", 51, 54),
    },
    "legacy/catalog.php": {
        ("interface", "Source", 5, 8),
        ("class", "Catalog", 10, 29),
        ("method", "Catalog.__construct", 14, 16),
        ("method", "Catalog.rows", 18, 22),
        ("method", "Catalog.sorted", 24, 28),
        ("function", "catalog_of", 31, 34),
        ("function", "clean", 36, 39),
    },
    "jobs/report.rb": {
        ("class", "Shop", 3, 26),
        ("class", "Shop.Report", 4, 25),
        ("method", "Shop.Report.initialize", 8, 10),
        ("method", "Shop.Report.to_s", 12, 14),
        ("method", "Shop.Report.build", 16, 18),
        ("method", "Shop.Report.summary", 22, 24),
        ("function", "run_report", 28, 30),
    },
}

# Every call in the files of the languages above that leads to a definition of the fixture.
CALLS: set[tuple[str, str]] = {
    ("OrdersController.Find", "OrderService.Load"),
    ("OrdersController.Create", "OrderService.Save"),
    ("OrderService.Save", "OrderService.Check"),
    ("loadOrder", "parse"),
    ("saveOrder", "encode"),
    ("saveOrder", "parse"),
    ("OrderCard", "loadOrder"),
    ("OrderCard", "Panel"),
    ("App", "OrderCard"),
    ("formatMoney", "round"),
    ("Cart.add", "Cart.total"),
    ("Cart.total", "formatMoney"),
    ("Invoice.total", "Taxes.withTax"),
    ("Invoice.Builder.build", "Invoice"),
    ("Proxy.Handle", "forward"),
    ("Price.discounted", "Price.new"),
    ("Price.discounted", "apply"),
    ("Catalog.rows", "Catalog.sorted"),
    ("catalog_of", "Catalog"),
    ("catalog_of", "clean"),
    ("Shop.Report.to_s", "Shop.Report.summary"),
    ("run_report", "Shop.Report.build"),
    ("run_report", "Shop.Report.to_s"),
}

# Of these, the calls of a method on an object. The basic readers do not know its type and leave
# them open (notes/sprint-26.md, K6).
ON_OBJECTS: set[tuple[str, str]] = {
    ("OrdersController.Find", "OrderService.Load"),
    ("OrdersController.Create", "OrderService.Save"),
    ("run_report", "Shop.Report.to_s"),
}

# class -> base, both defined in the fixture
BASES: set[tuple[str, str]] = {
    ("OrderService", "IOrderService"),
    ("Invoice", "Priced"),
    ("Catalog", "Source"),
}
