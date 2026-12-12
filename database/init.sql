
CREATE TABLE IF NOT EXISTS branches (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    location VARCHAR(150) NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id SERIAL PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    barcode VARCHAR(50) UNIQUE,
    category VARCHAR(100),
    price NUMERIC(12,2) NOT NULL CHECK (price >= 0),
    stock_quantity INTEGER NOT NULL DEFAULT 0 CHECK (stock_quantity >= 0),
    minimum_stock INTEGER NOT NULL DEFAULT 5,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS branch_inventory (
    branch_id INTEGER REFERENCES branches(id),
    product_id INTEGER REFERENCES products(id),
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    PRIMARY KEY (branch_id, product_id)
);

CREATE TABLE IF NOT EXISTS customers (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    phone VARCHAR(30) UNIQUE,
    loyalty_points INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS suppliers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    phone VARCHAR(30),
    email VARCHAR(150)
);

CREATE TABLE IF NOT EXISTS sales (
    id SERIAL PRIMARY KEY,
    branch_id INTEGER REFERENCES branches(id),
    customer_id INTEGER REFERENCES customers(id),
    total_amount NUMERIC(12,2) NOT NULL,
    sale_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sale_items (
    id SERIAL PRIMARY KEY,
    sale_id INTEGER REFERENCES sales(id) ON DELETE CASCADE,
    product_id INTEGER REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12,2) NOT NULL,
    subtotal NUMERIC(12,2) NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_orders (
    id SERIAL PRIMARY KEY,
    supplier_id INTEGER REFERENCES suppliers(id),
    branch_id INTEGER REFERENCES branches(id),
    status VARCHAR(30) DEFAULT 'PENDING',
    order_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS supplier_order_items (
    id SERIAL PRIMARY KEY,
    order_id INTEGER REFERENCES supplier_orders(id) ON DELETE CASCADE,
    product_id INTEGER REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0)
);

-- Insert the three FreshMart branches
INSERT INTO branches (name, location)
VALUES
    ('FreshMart Kigali City', 'Kigali City'),
    ('FreshMart Remera', 'Remera'),
    ('FreshMart Nyabugogo', 'Nyabugogo')
ON CONFLICT DO NOTHING;

-- Sample products
INSERT INTO products (name, barcode, category, price, stock_quantity, minimum_stock)
VALUES
    ('Rice 5kg', 'FM1001', 'Food', 8500, 50, 10),
    ('Cooking Oil 3L', 'FM1002', 'Food', 12000, 30, 8),
    ('Sugar 2kg', 'FM1003', 'Food', 3000, 60, 15),
    ('Milk 1L', 'FM1004', 'Dairy', 1500, 40, 10),
    ('Bread', 'FM1005', 'Bakery', 1200, 25, 5)
ON CONFLICT (barcode) DO NOTHING;

INSERT INTO customers (full_name, phone)
VALUES ('Demo Customer', '0780000000')
ON CONFLICT (phone) DO NOTHING;

INSERT INTO suppliers (name, phone, email)
VALUES
    ('Kigali Food Suppliers', '0781111111', 'sales@kigalifoods.example'),
    ('Rwanda Wholesale Ltd', '0782222222', 'info@rwandawholesale.example');
