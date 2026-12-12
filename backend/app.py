
import os
import logging
from decimal import Decimal, InvalidOperation

import psycopg
from psycopg import errors
from flask import Flask, jsonify, request
from flask.json.provider import DefaultJSONProvider
from psycopg.rows import dict_row

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)


class FreshMartJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return DefaultJSONProvider.default(obj)


app.json_provider_class = FreshMartJSONProvider
app.json = app.json_provider_class(app)

DATABASE_URL = os.getenv("DATABASE_URL")


def get_db():
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL environment variable is not configured."
        )

    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def error_response(message, status=400):
    return jsonify({"error": message}), status


def get_json_data():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def positive_integer(value, field_name, allow_zero=False):
    try:
        number = int(value)
    except (ValueError, TypeError):
        raise ValueError(f"{field_name} must be a whole number.")

    if str(number) != str(value).strip() and not isinstance(value, int):
        raise ValueError(f"{field_name} must be a whole number.")

    if number < 0 or (number == 0 and not allow_zero):
        requirement = "zero or greater" if allow_zero else "greater than zero"
        raise ValueError(f"{field_name} must be {requirement}.")

    return number


@app.route("/api/health", methods=["GET"])
def health():
    try:
        with get_db() as conn:
            conn.execute("SELECT 1")

        return jsonify({
            "status": "healthy",
            "application": "FreshMart REST API",
            "database": "connected"
        }), 200

    except Exception:
        app.logger.exception("Health check failed")
        return error_response(
            "FreshMart is temporarily unavailable. Please try again later.",
            503
        )


@app.route("/api/branches", methods=["GET"])
def get_branches():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM branches ORDER BY id"
        ).fetchall()
    return jsonify(rows)


@app.route("/api/products", methods=["GET"])
def get_products():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM products ORDER BY id"
        ).fetchall()
    return jsonify(rows)


@app.route("/api/products/<int:product_id>", methods=["PUT"])
def update_product(product_id):
    data = get_json_data()

    name = str(data.get("name", "")).strip()
    barcode = str(data.get("barcode") or "").strip() or None
    category = str(data.get("category") or "").strip() or None

    if not name:
        return error_response("Product name is required.")

    if len(name) > 150:
        return error_response("Product name cannot exceed 150 characters.")

    if barcode and len(barcode) > 50:
        return error_response("Barcode cannot exceed 50 characters.")

    try:
        price = Decimal(str(data["price"]))
        if not price.is_finite() or price < 0:
            raise ValueError
    except (KeyError, InvalidOperation, ValueError, TypeError):
        return error_response("Enter a valid price of zero or greater.")

    try:
        with get_db() as conn:
            existing = conn.execute(
                "SELECT id FROM products WHERE id = %s",
                (product_id,)
            ).fetchone()

            if not existing:
                return error_response("Product not found.", 404)

            if barcode:
                duplicate = conn.execute("""
                    SELECT id FROM products
                    WHERE barcode = %s AND id != %s
                """, (barcode, product_id)).fetchone()

                if duplicate:
                    return error_response(
                        "This barcode belongs to another product."
                    )

            product = conn.execute("""
                UPDATE products
                SET name = %s,
                    barcode = %s,
                    category = %s,
                    price = %s
                WHERE id = %s
                RETURNING *
            """, (name, barcode, category, price, product_id)).fetchone()

        return jsonify({
            "message": "Product updated successfully!",
            "product": product
        })

    except errors.UniqueViolation:
        return error_response("This barcode is already registered.")
    except Exception:
        app.logger.exception("Product update failed")
        return error_response("Could not update this product.", 500)


@app.route("/api/products/<int:product_id>/stock", methods=["PATCH"])
def adjust_product_stock(product_id):
    data = get_json_data()

    try:
        change = positive_integer(
            data.get("quantity"),
            "Quantity"
        )
    except ValueError as error:
        return error_response(str(error))

    action = data.get("action")

    if action not in ("add", "remove"):
        return error_response("Choose add or remove stock.")

    if action == "remove":
        change = -change

    try:
        with get_db() as conn:
            product = conn.execute("""
                SELECT id, name, stock_quantity
                FROM products
                WHERE id = %s
                FOR UPDATE
            """, (product_id,)).fetchone()

            if not product:
                return error_response("Product not found.", 404)

            new_stock = product["stock_quantity"] + change

            if new_stock < 0:
                return error_response(
                    f"Cannot remove that quantity. "
                    f"Available stock: {product['stock_quantity']}."
                )

            conn.execute("""
                UPDATE products
                SET stock_quantity = %s
                WHERE id = %s
            """, (new_stock, product_id))

        return jsonify({
            "message": (
                f"Stock updated successfully! "
                f"New stock: {new_stock}."
            ),
            "stock_quantity": new_stock
        })

    except Exception:
        app.logger.exception("Stock adjustment failed")
        return error_response("Could not update product stock.", 500)


@app.route("/api/products/<int:product_id>", methods=["DELETE"])
def delete_product(product_id):
    try:
        with get_db() as conn:
            product = conn.execute("""
                SELECT id, name
                FROM products
                WHERE id = %s
            """, (product_id,)).fetchone()

            if not product:
                return error_response("Product not found.", 404)

            conn.execute(
                "DELETE FROM products WHERE id = %s",
                (product_id,)
            )

        return jsonify({
            "message": f"{product['name']} deleted successfully."
        })

    except errors.ForeignKeyViolation:
        return error_response(
            "This product is already used in sales or supplier orders. "
            "It cannot be deleted because it is part of your business history. "
            "You can reduce its stock to zero instead.",
            409
        )

    except Exception:
        app.logger.exception("Product deletion failed")
        return error_response("Could not delete this product.", 500)


@app.route("/api/products", methods=["POST"])
def add_product():
    data = get_json_data()

    name = str(data.get("name", "")).strip()
    barcode = str(data.get("barcode") or "").strip() or None
    category = str(data.get("category") or "").strip() or None

    if not name:
        return error_response("Please enter the product name.")

    if len(name) > 150:
        return error_response("Product name cannot exceed 150 characters.")

    if barcode and len(barcode) > 50:
        return error_response("Barcode cannot exceed 50 characters.")

    if "price" not in data:
        return error_response("Please enter the product price.")

    try:
        price = Decimal(str(data["price"]))
        if not price.is_finite() or price < 0:
            raise ValueError
    except (InvalidOperation, ValueError, TypeError):
        return error_response("Enter a valid price of zero or greater.")

    try:
        stock = positive_integer(
            data.get("stock_quantity", 0),
            "Stock quantity",
            allow_zero=True
        )
        minimum_stock = positive_integer(
            data.get("minimum_stock", 5),
            "Minimum stock",
            allow_zero=True
        )
    except ValueError as error:
        return error_response(str(error))

    try:
        with get_db() as conn:

            # A barcode is the primary product identifier.
            if barcode:
                existing = conn.execute("""
                    SELECT id, name
                    FROM products
                    WHERE barcode = %s
                """, (barcode,)).fetchone()

                if existing:
                    return error_response(
                        f"This barcode is already registered to "
                        f"'{existing['name']}'. Please check the existing products."
                    )

            # If no barcode is supplied, check the name and category.
            else:
                existing = conn.execute("""
                    SELECT id, name
                    FROM products
                    WHERE LOWER(TRIM(name)) = LOWER(TRIM(%s))
                      AND category IS NOT DISTINCT FROM %s
                """, (name, category)).fetchone()

                if existing:
                    return error_response(
                        f"'{existing['name']}' already exists in this category. "
                        "Please check the existing products."
                    )

            product = conn.execute("""
                INSERT INTO products
                (name, barcode, category, price, stock_quantity, minimum_stock)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING *
            """, (
                name,
                barcode,
                category,
                price,
                stock,
                minimum_stock
            )).fetchone()

        return jsonify({
            "message": "Product added successfully!",
            "product": product
        }), 201

    except errors.UniqueViolation:
        return error_response(
            "This barcode is already registered. Please check the existing products."
        )
    except Exception:
        app.logger.exception("Could not add product")
        return error_response(
            "We could not add this product. Please try again.",
            500
        )


@app.route("/api/customers", methods=["GET"])
def get_customers():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM customers ORDER BY id"
        ).fetchall()
    return jsonify(rows)


@app.route("/api/suppliers", methods=["GET"])
def get_suppliers():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM suppliers ORDER BY id"
        ).fetchall()
    return jsonify(rows)


@app.route("/api/sales", methods=["GET"])
def get_sales():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT s.id, b.name AS branch,
                   s.total_amount, s.sale_date
            FROM sales s
            JOIN branches b ON s.branch_id = b.id
            ORDER BY s.sale_date DESC
        """).fetchall()
    return jsonify(rows)


@app.route("/api/reports/daily", methods=["GET"])
def daily_report():
    with get_db() as conn:
        report = conn.execute("""
            SELECT
                COUNT(*) AS total_transactions,
                COALESCE(SUM(total_amount), 0) AS total_sales
            FROM sales
            WHERE sale_date::date = CURRENT_DATE
        """).fetchone()

    return jsonify(report)


@app.route("/api/sales", methods=["POST"])
def create_sale():
    data = get_json_data()
    items = data.get("items", [])

    if not data.get("branch_id"):
        return error_response("Please select a branch.")

    if not isinstance(items, list) or not items:
        return error_response("Please add at least one product to the sale.")

    try:
        branch_id = positive_integer(data["branch_id"], "Branch")

        with get_db() as conn:
            with conn.transaction():

                branch = conn.execute(
                    "SELECT id FROM branches WHERE id = %s",
                    (branch_id,)
                ).fetchone()

                if not branch:
                    raise ValueError("The selected branch does not exist.")

                customer_id = data.get("customer_id")
                if customer_id:
                    customer_id = positive_integer(customer_id, "Customer")
                    customer = conn.execute(
                        "SELECT id FROM customers WHERE id = %s",
                        (customer_id,)
                    ).fetchone()

                    if not customer:
                        raise ValueError("The selected customer does not exist.")

                total = Decimal("0.00")
                prepared_items = []

                for item in items:
                    if not isinstance(item, dict):
                        raise ValueError("Invalid product information in the sale.")

                    if not item.get("product_id"):
                        raise ValueError("Please select a product.")

                    product_id = positive_integer(
                        item["product_id"], "Product"
                    )
                    quantity = positive_integer(
                        item.get("quantity"), "Quantity"
                    )

                    product = conn.execute("""
                        SELECT id, name, price, stock_quantity
                        FROM products
                        WHERE id = %s
                        FOR UPDATE
                    """, (product_id,)).fetchone()

                    if not product:
                        raise ValueError("The selected product was not found.")

                    if product["stock_quantity"] < quantity:
                        raise ValueError(
                            f"Insufficient stock for {product['name']}. "
                            f"Available stock: {product['stock_quantity']}."
                        )

                    subtotal = product["price"] * quantity
                    total += subtotal
                    prepared_items.append((product, quantity, subtotal))

                sale = conn.execute("""
                    INSERT INTO sales
                    (branch_id, customer_id, total_amount)
                    VALUES (%s, %s, %s)
                    RETURNING id
                """, (branch_id, customer_id, total)).fetchone()

                for product, quantity, subtotal in prepared_items:
                    conn.execute("""
                        INSERT INTO sale_items
                        (sale_id, product_id, quantity, unit_price, subtotal)
                        VALUES (%s, %s, %s, %s, %s)
                    """, (
                        sale["id"],
                        product["id"],
                        quantity,
                        product["price"],
                        subtotal
                    ))

                    conn.execute("""
                        UPDATE products
                        SET stock_quantity = stock_quantity - %s
                        WHERE id = %s
                    """, (quantity, product["id"]))

                    conn.execute("""
                        INSERT INTO branch_inventory
                        (branch_id, product_id, quantity)
                        VALUES (%s, %s, 0)
                        ON CONFLICT (branch_id, product_id)
                        DO NOTHING
                    """, (branch_id, product["id"]))

                    conn.execute("""
                        UPDATE branch_inventory
                        SET quantity = GREATEST(0, quantity - %s)
                        WHERE branch_id = %s AND product_id = %s
                    """, (quantity, branch_id, product["id"]))

                if customer_id:
                    points = int(total // Decimal("1000"))
                    conn.execute("""
                        UPDATE customers
                        SET loyalty_points = loyalty_points + %s
                        WHERE id = %s
                    """, (points, customer_id))

        return jsonify({
            "message": "Sale completed successfully!",
            "sale_id": sale["id"],
            "total_amount": str(total)
        }), 201

    except ValueError as error:
        return error_response(str(error))
    except Exception:
        app.logger.exception("Could not complete sale")
        return error_response(
            "We could not complete the sale. Please try again.",
            500
        )


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return error_response(
            "The requested service could not be found.",
            404
        )
    return "Page not found", 404


@app.errorhandler(405)
def method_not_allowed(error):
    if request.path.startswith("/api/"):
        return error_response(
            "This action is not allowed.",
            405
        )
    return "Method not allowed", 405


@app.errorhandler(500)
def internal_error(error):
    app.logger.exception("Unexpected server error")
    if request.path.startswith("/api/"):
        return error_response(
            "Something went wrong on our server. Please try again later.",
            500
        )
    return "Something went wrong. Please try again later.", 500


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 5000)),
        debug=False
    )
