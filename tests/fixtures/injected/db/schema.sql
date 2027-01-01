CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE stock (
  item TEXT NOT NULL,
  order_id INTEGER REFERENCES orders (id),
  free INTEGER NOT NULL
);
