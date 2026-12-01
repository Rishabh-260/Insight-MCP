BEGIN;

CREATE SCHEMA analytics;

CREATE TABLE analytics.customers (
    customer_id integer PRIMARY KEY,
    region text NOT NULL,
    segment text NOT NULL
);
CREATE TABLE analytics.products (
    product_id integer PRIMARY KEY,
    product_name text NOT NULL,
    category text NOT NULL
);
CREATE TABLE analytics.orders (
    order_id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES analytics.customers,
    order_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('completed', 'cancelled', 'returned'))
);
CREATE TABLE analytics.order_items (
    order_id integer NOT NULL REFERENCES analytics.orders,
    line_number integer NOT NULL,
    product_id integer NOT NULL REFERENCES analytics.products,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(10, 2) NOT NULL CHECK (unit_price >= 0),
    PRIMARY KEY (order_id, line_number)
);

COMMENT ON TABLE analytics.customers IS 'Synthetic customer accounts with sales region and segment.';
COMMENT ON TABLE analytics.products IS 'Product catalog and category.';
COMMENT ON TABLE analytics.orders IS 'Synthetic retail orders placed January through June 2025.';
COMMENT ON TABLE analytics.order_items IS 'Line items at the price paid. Join to orders and include completed orders only for revenue.';
COMMENT ON COLUMN analytics.order_items.unit_price IS 'USD per unit, excluding taxes and shipping.';

INSERT INTO analytics.customers
SELECT n, (ARRAY['North', 'South', 'East', 'West'])[1 + (n - 1) % 4],
       (ARRAY['Consumer', 'Small Business', 'Enterprise'])[1 + (n - 1) % 3]
FROM generate_series(1, 48) AS g(n);

INSERT INTO analytics.products VALUES
    (1, 'Task lamp', 'Lighting'),
    (2, 'Floor lamp', 'Lighting'),
    (3, 'Table lamp', 'Lighting'),
    (4, 'Notebook set', 'Stationery'),
    (5, 'Desk planner', 'Stationery'),
    (6, 'Pen set', 'Stationery'),
    (7, 'Desk organizer', 'Workspace'),
    (8, 'Monitor stand', 'Workspace'),
    (9, 'Desk mat', 'Workspace');

INSERT INTO analytics.orders
SELECT n, 1 + (n * 17 + n / 13) % 48, DATE '2025-01-01' + (n * 7) % 181,
       CASE WHEN n % 13 = 0 THEN 'cancelled' WHEN n % 17 = 0 THEN 'returned'
            ELSE 'completed' END
FROM generate_series(1, 720) AS g(n);

INSERT INTO analytics.order_items
SELECT o.order_id, line, p.product_id, 1 + (o.order_id + line * 5 + p.product_id) % 4,
       (ARRAY[39, 89, 59, 14, 22, 18, 29, 69, 32])[p.product_id]
FROM analytics.orders AS o
CROSS JOIN LATERAL generate_series(1, 1 + o.order_id % 3) AS g(line)
JOIN analytics.products AS p ON p.product_id = 1 + (o.order_id * 5 + line * 2) % 9;

CREATE INDEX orders_customer_idx ON analytics.orders (customer_id);
CREATE INDEX orders_date_idx ON analytics.orders (order_date);
CREATE INDEX items_product_idx ON analytics.order_items (product_id);

CREATE ROLE insight_reader LOGIN PASSWORD 'insight_reader' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER ROLE insight_reader SET default_transaction_read_only = on;
REVOKE TEMPORARY ON DATABASE insight FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA analytics FROM PUBLIC;
GRANT CONNECT ON DATABASE insight TO insight_reader;
GRANT USAGE ON SCHEMA analytics TO insight_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO insight_reader;

COMMIT;
