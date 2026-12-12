
import os
import pytest
import psycopg

from backend import app as app_module


TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@pytest.fixture
def client(monkeypatch):
    if not TEST_DATABASE_URL:
        pytest.fail(
            "Set TEST_DATABASE_URL before running integration tests."
        )

    # Direct application database connections to the test database.
    monkeypatch.setattr(
        app_module,
        "DATABASE_URL",
        TEST_DATABASE_URL
    )

    # Reset test data before every test.
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        conn.execute("""
            TRUNCATE TABLE
                supplier_order_items,
                supplier_orders,
                sale_items,
                sales,
                branch_inventory,
                products,
                customers,
                suppliers,
                branches
            RESTART IDENTITY CASCADE
        """)

        conn.execute("""
            INSERT INTO branches (name, location)
            VALUES ('Test Branch', 'Kigali')
        """)

        conn.execute("""
            INSERT INTO products
                (name, barcode, category, price, stock_quantity, minimum_stock)
            VALUES
                ('Test Rice', 'TEST001', 'Food', 1000, 20, 5)
        """)

        conn.execute("""
            INSERT INTO customers (full_name, phone)
            VALUES ('Test Customer', '0789999999')
        """)

    return app_module.app.test_client()


def test_database_health(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json["status"] == "healthy"
    assert response.json["database"] == "connected"


def test_get_products(client):
    response = client.get("/api/products")

    assert response.status_code == 200
    assert len(response.json) == 1
    assert response.json[0]["name"] == "Test Rice"


def test_add_product(client):
    response = client.post("/api/products", json={
        "name": "Test Milk",
        "barcode": "TEST002",
        "category": "Dairy",
        "price": 1500,
        "stock_quantity": 10,
        "minimum_stock": 3
    })

    assert response.status_code == 201
    assert response.json["product"]["name"] == "Test Milk"


def test_update_product(client):
    response = client.put("/api/products/1", json={
        "name": "Updated Test Rice",
        "barcode": "TEST001",
        "category": "Food",
        "price": 1200
    })

    assert response.status_code == 200
    assert response.json["product"]["name"] == "Updated Test Rice"


def test_adjust_stock(client):
    response = client.patch("/api/products/1/stock", json={
        "action": "add",
        "quantity": 5
    })

    assert response.status_code == 200
    assert response.json["stock_quantity"] == 25


def test_complete_sale(client):
    response = client.post("/api/sales", json={
        "branch_id": 1,
        "customer_id": 1,
        "items": [
            {
                "product_id": 1,
                "quantity": 2
            }
        ]
    })

    assert response.status_code == 201
    assert response.json["total_amount"] == "2000.00"

    with psycopg.connect(TEST_DATABASE_URL) as conn:
        product = conn.execute(
            "SELECT stock_quantity FROM products WHERE id = 1"
        ).fetchone()

        customer = conn.execute(
            "SELECT loyalty_points FROM customers WHERE id = 1"
        ).fetchone()

        sale_count = conn.execute(
            "SELECT COUNT(*) FROM sales"
        ).fetchone()[0]

    assert product[0] == 18
    assert customer[0] == 2
    assert sale_count == 1


def test_reject_sale_with_insufficient_stock(client):
    response = client.post("/api/sales", json={
        "branch_id": 1,
        "customer_id": 1,
        "items": [
            {
                "product_id": 1,
                "quantity": 100
            }
        ]
    })

    assert response.status_code == 400
    assert "Insufficient stock" in response.json["error"]

    with psycopg.connect(TEST_DATABASE_URL) as conn:
        product = conn.execute(
            "SELECT stock_quantity FROM products WHERE id = 1"
        ).fetchone()

        sale_count = conn.execute(
            "SELECT COUNT(*) FROM sales"
        ).fetchone()[0]

    assert product[0] == 20
    assert sale_count == 0
