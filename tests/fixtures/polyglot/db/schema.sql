-- The tables of the shop.
CREATE TABLE customers (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL DEFAULT 'a;b'
);

CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers (id),
    total       NUMERIC NOT NULL
);

CREATE FUNCTION touch() RETURNS trigger AS $$
BEGIN
    NEW.total := NEW.total;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE INDEX orders_by_customer ON orders (customer_id);
