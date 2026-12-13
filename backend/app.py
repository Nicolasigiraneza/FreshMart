
import os
import re
import logging
import secrets
from functools import wraps
from datetime import timedelta
from decimal import Decimal, InvalidOperation

import psycopg
from psycopg import errors
from flask import Flask, jsonify, request, session
from flask.json.provider import DefaultJSONProvider
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
logging.basicConfig(level=logging.INFO)

ROLES = ("admin", "branch_manager", "inventory_manager", "cashier")


class FreshMartJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return DefaultJSONProvider.default(obj)


app.json_provider_class = FreshMartJSONProvider
app.json = app.json_provider_class(app)

DATABASE_URL = os.getenv("DATABASE_URL")
_SCHEMA_READY = False


def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL environment variable is not configured.")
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


def ensure_schema():
    """Run the compatibility migration once per backend worker process."""
    global _SCHEMA_READY

    if _SCHEMA_READY:
        return

    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id BIGSERIAL PRIMARY KEY,
                full_name VARCHAR(150) NOT NULL,
                email VARCHAR(254) NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role VARCHAR(30) NOT NULL DEFAULT 'cashier'
                    CHECK (role IN ('admin','branch_manager','inventory_manager','cashier')),
                requested_role VARCHAR(30) NOT NULL DEFAULT 'cashier',
                status VARCHAR(20) NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active','pending','disabled')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            ALTER TABLE users
            ADD COLUMN IF NOT EXISTS requested_role VARCHAR(30) NOT NULL DEFAULT 'cashier'
        """)

        conn.execute("""
            ALTER TABLE users
            ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'active'
        """)

        conn.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check")

        conn.execute("""
            ALTER TABLE users
            ADD CONSTRAINT users_role_check
            CHECK (role IN ('admin','branch_manager','inventory_manager','cashier'))
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_branch_access (
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
                PRIMARY KEY(user_id, branch_id)
            )
        """)

        conn.execute("""
            ALTER TABLE branch_inventory
            ADD COLUMN IF NOT EXISTS minimum_stock INTEGER NOT NULL DEFAULT 5
        """)

        # Retain the legacy column for database compatibility.
        # Application prices are now read from products.price.
        conn.execute("""
            ALTER TABLE branch_inventory
            ADD COLUMN IF NOT EXISTS price NUMERIC(12,2)
        """)

        # Products are assigned only when explicitly added to a branch.

        # Create the bootstrap administrator only when explicitly configured
        # and no administrator exists.
        admin_email = os.getenv("INITIAL_ADMIN_EMAIL", "").strip().lower()
        admin_password = os.getenv("INITIAL_ADMIN_PASSWORD", "")
        admin_name = os.getenv(
            "INITIAL_ADMIN_NAME",
            "FreshMart Administrator"
        ).strip()

        if admin_email and admin_password:
            admins = conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role='admin'"
            ).fetchone()["n"]

            if admins == 0:
                conn.execute("""
                    INSERT INTO users(
                        full_name, email, password_hash,
                        role, requested_role, status
                    )
                    VALUES (%s, %s, %s, 'admin', 'admin', 'active')
                    ON CONFLICT(email) DO NOTHING
                """, (
                    admin_name,
                    admin_email,
                    generate_password_hash(admin_password)
                ))

    _SCHEMA_READY = True


def current_user():
    return session.get("user")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user_id = session.get("user_id")

        if not user_id:
            return error_response("Please sign in to continue.", 401)

        # Re-check account status and role so disabled users lose access immediately.
        with get_db() as conn:
            user = conn.execute(
                "SELECT role,status FROM users WHERE id=%s",
                (user_id,)
            ).fetchone()

            if not user or user["status"] != "active":
                session.clear()
                return error_response(
                    "Your account is not active. Please contact an administrator.",
                    401
                )

            session["role"] = user["role"]
            selected_branch = session.get("branch_id")

            if selected_branch and not allowed_branch(
                conn, user_id, user["role"], selected_branch
            ):
                session.pop("branch_id", None)

        return view(*args, **kwargs)

    return wrapped


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if session.get("role") not in roles:
                return error_response(
                    "Your account role does not have permission for this action.",
                    403
                )
            return view(*args, **kwargs)

        return wrapped

    return decorator


def branch_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not session.get("branch_id"):
            return error_response(
                "Select an authorized branch before using branch operations.",
                409
            )
        return view(*args, **kwargs)

    return wrapped


def branch_roles(*roles):
    def decorator(view):
        @wraps(view)
        @branch_required
        def wrapped(*args, **kwargs):
            if session.get("role") not in roles:
                return error_response(
                    "Your account role does not have permission for this action.",
                    403
                )
            return view(*args, **kwargs)

        return wrapped

    return decorator


def public_user(row):
    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "status": row["status"]
    }


def allowed_branch(conn, user_id, role, branch_id):
    if role == "admin":
        return conn.execute(
            "SELECT id,name,location FROM branches WHERE id=%s",
            (branch_id,)
        ).fetchone()

    return conn.execute("""
        SELECT b.id,b.name,b.location
        FROM branches b
        JOIN user_branch_access a ON a.branch_id=b.id
        WHERE a.user_id=%s AND b.id=%s
    """, (user_id, branch_id)).fetchone()


@app.before_request
def prepare_schema():
    # Keep existing Compose/Kubernetes persistent databases compatible.
    if request.path != "/api/health":
        try:
            ensure_schema()
        except Exception:
            app.logger.exception("Database schema preparation failed")
            return error_response(
                "Database setup is not ready. Check the database connection and migration.",
                503
            )


@app.route("/api/health")
def health():
    try:
        with get_db() as conn:
            conn.execute("SELECT 1")

        return jsonify({
            "status": "healthy",
            "application": "FreshMart REST API",
            "database": "connected"
        })

    except Exception:
        app.logger.exception("Health check failed")
        return error_response("FreshMart is temporarily unavailable.", 503)


@app.route("/api/public/branches")
def public_branches():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id,name,location FROM branches ORDER BY id"
        ).fetchall()

    return jsonify(rows)


@app.route("/api/auth/signup", methods=["POST"])
def signup():
    data = get_json_data()

    name = str(data.get("full_name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = data.get("password", "")
    requested = str(data.get("role", "cashier")).strip().lower()
    branch_id = data.get("branch_id")

    if len(name) < 2 or len(name) > 150:
        return error_response("Full name must be between 2 and 150 characters.")

    if len(email) > 254 or not re.fullmatch(
        r"[^\s@]+@[^\s@]+\.[^\s@]+", email
    ):
        return error_response("Enter a valid email address.")

    if not isinstance(password, str) or len(password) < 10 or len(password) > 256:
        return error_response(
            "Password must contain between 10 and 256 characters."
        )

    if requested not in ("cashier", "inventory_manager", "branch_manager"):
        return error_response(
            "Choose a valid staff role. Administrator accounts are created by system setup."
        )

    try:
        branch_id = positive_integer(branch_id, "Preferred branch")
    except ValueError as e:
        return error_response(str(e))

    try:
        with get_db() as conn:
            branch = conn.execute(
                "SELECT id FROM branches WHERE id=%s",
                (branch_id,)
            ).fetchone()

            if not branch:
                return error_response("Choose a valid branch.")

            # Cashier requests can be activated immediately;
            # elevated roles await administrator approval.
            status = "active" if requested == "cashier" else "pending"
            role = "cashier"

            user = conn.execute("""
                INSERT INTO users(
                    full_name,email,password_hash,role,requested_role,status
                )
                VALUES(%s,%s,%s,%s,%s,%s)
                RETURNING id,full_name,email,role,status
            """, (
                name,
                email,
                generate_password_hash(password),
                role,
                requested,
                status
            )).fetchone()

            conn.execute("""
                INSERT INTO user_branch_access(user_id,branch_id)
                VALUES(%s,%s)
            """, (user["id"], branch_id))

        if status == "pending":
            return jsonify({
                "message": (
                    f"Your {requested.replace('_',' ')} request was submitted. "
                    "An administrator must approve it before you can sign in."
                ),
                "pending": True
            }), 201

        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        session["role"] = user["role"]

        return jsonify({
            "message": "Account created. Please choose your branch to continue.",
            "user": public_user(user)
        }), 201

    except errors.UniqueViolation:
        return error_response("An account with this email already exists.", 409)

    except Exception:
        app.logger.exception("Signup failed")
        return error_response("Could not create your account.", 500)


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = get_json_data()

    email = str(data.get("email", "")).strip().lower()
    password = data.get("password", "")

    if not email or not isinstance(password, str):
        return error_response("Enter your email and password.")

    with get_db() as conn:
        user = conn.execute("""
            SELECT id,full_name,email,password_hash,role,status
            FROM users WHERE email=%s
        """, (email,)).fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        return error_response("Email or password is incorrect.", 401)

    if user["status"] != "active":
        return error_response(
            "Your account is awaiting administrator approval or has been disabled.",
            403
        )

    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = user["role"]

    return jsonify({
        "message": "Signed in successfully.",
        "user": public_user(user)
    })


@app.route("/api/auth/me")
def auth_me():
    if not session.get("user_id"):
        return jsonify({"authenticated": False})

    with get_db() as conn:
        user = conn.execute("""
            SELECT id,full_name,email,role,status
            FROM users WHERE id=%s
        """, (session["user_id"],)).fetchone()

        if not user or user["status"] != "active":
            session.clear()
            return jsonify({"authenticated": False})

        branches = conn.execute("""
            SELECT b.id,b.name,b.location
            FROM branches b
            LEFT JOIN user_branch_access a
                ON a.branch_id=b.id AND a.user_id=%s
            WHERE %s='admin' OR a.user_id IS NOT NULL
            ORDER BY b.id
        """, (user["id"], user["role"])).fetchall()

        selected = (
            allowed_branch(
                conn,
                user["id"],
                user["role"],
                session.get("branch_id")
            )
            if session.get("branch_id") else None
        )

    return jsonify({
        "authenticated": True,
        "user": public_user(user),
        "branches": branches,
        "selected_branch": selected
    })


@app.route("/api/auth/branches")
@login_required
def auth_branches():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT b.id,b.name,b.location
            FROM branches b
            LEFT JOIN user_branch_access a
                ON a.branch_id=b.id AND a.user_id=%s
            WHERE %s='admin' OR a.user_id IS NOT NULL
            ORDER BY b.id
        """, (session["user_id"], session["role"])).fetchall()

    return jsonify(rows)


@app.route("/api/auth/select-branch", methods=["POST"])
@login_required
def select_branch():
    try:
        branch_id = positive_integer(
            get_json_data().get("branch_id"),
            "Branch"
        )
    except ValueError as e:
        return error_response(str(e))

    with get_db() as conn:
        branch = allowed_branch(
            conn,
            session["user_id"],
            session["role"],
            branch_id
        )

    if not branch:
        return error_response(
            "You are not authorized to access that branch.",
            403
        )

    session["branch_id"] = branch_id

    return jsonify({
        "message": f"Switched to {branch['name']}.",
        "branch": branch
    })


@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"message": "You have been signed out."})




@app.route("/api/admin/users")
@roles_required("admin")
def admin_users():
    branch_id = session.get("branch_id")

    if not branch_id:
        return error_response(
            "Select a branch before viewing user requests.",
            409
        )

    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                u.id,u.full_name,u.email,u.role,u.requested_role,
                u.status,u.created_at,
                COALESCE(
                    json_agg(
                        json_build_object('id',b.id,'name',b.name)
                    ) FILTER (WHERE b.id IS NOT NULL),
                    '[]'
                ) AS branches
            FROM users u
            LEFT JOIN user_branch_access a ON a.user_id=u.id
            LEFT JOIN branches b ON b.id=a.branch_id
            WHERE u.status <> 'pending'
               OR a.branch_id = %s
            GROUP BY u.id
            ORDER BY u.created_at DESC
        """, (branch_id,)).fetchall()

    return jsonify(rows)


@app.route("/api/admin/users/<int:user_id>/approve", methods=["PATCH"])
@roles_required("admin")
def approve_user(user_id):
    data = get_json_data()

    try:
        branch_id = positive_integer(data.get("branch_id"), "Branch")
    except ValueError as e:
        return error_response(str(e))

    with get_db() as conn:
        user = conn.execute("""
            SELECT id,full_name,email,requested_role
            FROM users
            WHERE id=%s AND status='pending'
        """, (user_id,)).fetchone()

        if not user:
            return error_response(
                "Pending user request not found.",
                404
            )

        requested_branch = conn.execute("""
            SELECT branch_id
            FROM user_branch_access
            WHERE user_id=%s
            ORDER BY branch_id
            LIMIT 1
        """, (user_id,)).fetchone()

        if not requested_branch:
            return error_response(
                "The user has no requested branch.",
                400
            )

        if branch_id != requested_branch["branch_id"]:
            return error_response(
                "You can only approve this user for the branch they requested.",
                400
            )

        role = user["requested_role"]

        if role not in ("branch_manager", "inventory_manager"):
            return error_response(
                "Invalid requested staff role.",
                400
            )

        updated_user = conn.execute("""
            UPDATE users
            SET role=%s,status='active'
            WHERE id=%s
            RETURNING id,full_name,email,role,status
        """, (role, user_id)).fetchone()

    return jsonify({
        "message": "User approved for their requested branch.",
        "user": public_user(updated_user)
    })



@app.route("/api/admin/users/<int:user_id>/disable", methods=["PATCH"])
@roles_required("admin")
def disable_user(user_id):
    with get_db() as conn:
        row = conn.execute("""
            UPDATE users
            SET status='disabled'
            WHERE id=%s AND role!='admin'
            RETURNING id
        """, (user_id,)).fetchone()

    if not row:
        return error_response(
            "User not found or administrator account cannot be disabled here.",
            404
        )

    return jsonify({"message": "User account disabled."})


@app.route("/api/branches")
@login_required
def get_branches():
    return auth_branches()


@app.route("/api/products")
@branch_required
def get_products():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                p.id,
                p.name,
                p.barcode,
                p.category,
                p.price AS price,
                COALESCE(bi.quantity,0) AS stock_quantity,
                COALESCE(bi.minimum_stock,p.minimum_stock,5) AS minimum_stock,
                p.created_at
            FROM products p
            JOIN branch_inventory bi ON bi.product_id=p.id
            WHERE bi.branch_id=%s
            ORDER BY p.id
        """, (session["branch_id"],)).fetchall()

    return jsonify(rows)


@app.route("/api/products", methods=["POST"])
@branch_roles("admin", "branch_manager", "inventory_manager")
def add_product():
    data = get_json_data()

    name = str(data.get("name", "")).strip()
    barcode = str(data.get("barcode") or "").strip() or None
    category = str(data.get("category") or "").strip() or None

    if not name or len(name) > 150:
        return error_response(
            "Product name is required and must be at most 150 characters."
        )

    try:
        price = Decimal(str(data.get("price")))

        if not price.is_finite() or price < 0:
            raise ValueError

        stock = positive_integer(
            data.get("stock_quantity", 0),
            "Stock quantity",
            True
        )

        minimum = positive_integer(
            data.get("minimum_stock", 5),
            "Minimum stock",
            True
        )

    except (InvalidOperation, ValueError, TypeError) as e:
        return error_response(
            str(e) if isinstance(e, ValueError) and str(e)
            else "Enter valid price and stock values."
        )

    try:
        with get_db() as conn:
            product = None

            # If a barcode is supplied, identify the catalogue product by barcode.
            if barcode:
                product = conn.execute("""
                    SELECT id,name,barcode,category
                    FROM products
                    WHERE barcode=%s
                """, (barcode,)).fetchone()

                if product:
                    same_name = (
                        product["name"].strip().casefold()
                        == name.casefold()
                    )

                    existing_category = (
                        product["category"].strip().casefold()
                        if product["category"] else None
                    )

                    submitted_category = (
                        category.casefold() if category else None
                    )

                    if (
                        not same_name
                        or existing_category != submitted_category
                    ):
                        return error_response(
                            f"Barcode {barcode} already belongs to "
                            f"'{product['name']}' in category "
                            f"'{product['category'] or 'Uncategorized'}'. "
                            "Use a different barcode for this product.",
                            409
                        )

            # Without a barcode, look for an existing product by name/category.
            else:
                product = conn.execute("""
                    SELECT id,name,barcode,category
                    FROM products
                    WHERE LOWER(TRIM(name))=LOWER(TRIM(%s))
                      AND LOWER(TRIM(category))
                          IS NOT DISTINCT FROM LOWER(TRIM(%s))
                    ORDER BY id
                    LIMIT 1
                """, (name, category)).fetchone()

            if product:
                existing = conn.execute("""
                    SELECT 1
                    FROM branch_inventory
                    WHERE branch_id=%s AND product_id=%s
                """, (
                    session["branch_id"],
                    product["id"]
                )).fetchone()

                if existing:
                    return error_response(
                        "This product is already listed in the selected branch.",
                        409
                    )

                # Add this existing catalogue product to this branch.
                # Only stock and minimum stock are branch-specific.
                # The shared price remains products.price.
                conn.execute("""
                    INSERT INTO branch_inventory(
                        branch_id,product_id,quantity,minimum_stock
                    )
                    VALUES(%s,%s,%s,%s)
                """, (
                    session["branch_id"],
                    product["id"],
                    stock,
                    minimum
                ))

                result = conn.execute("""
                    SELECT
                        p.id,
                        p.name,
                        p.barcode,
                        p.category,
                        p.price,
                        bi.quantity AS stock_quantity,
                        bi.minimum_stock
                    FROM products p
                    JOIN branch_inventory bi ON bi.product_id=p.id
                    WHERE bi.branch_id=%s AND p.id=%s
                """, (
                    session["branch_id"],
                    product["id"]
                )).fetchone()

                return jsonify({
                    "message": "Existing catalogue product added to this branch.",
                    "product": result
                }), 201

            # Create a new shared catalogue product.
            product = conn.execute("""
                INSERT INTO products(
                    name,barcode,category,price,stock_quantity,minimum_stock
                )
                VALUES(%s,%s,%s,%s,0,%s)
                RETURNING id,name,barcode,category
            """, (
                name,
                barcode,
                category,
                price,
                minimum
            )).fetchone()

            # Assign the new product only to the selected branch.
            conn.execute("""
                INSERT INTO branch_inventory(
                    branch_id,product_id,quantity,minimum_stock
                )
                VALUES(%s,%s,%s,%s)
            """, (
                session["branch_id"],
                product["id"],
                stock,
                minimum
            ))

            result = conn.execute("""
                SELECT
                    p.id,
                    p.name,
                    p.barcode,
                    p.category,
                    p.price,
                    bi.quantity AS stock_quantity,
                    bi.minimum_stock
                FROM products p
                JOIN branch_inventory bi ON bi.product_id=p.id
                WHERE bi.branch_id=%s AND p.id=%s
            """, (
                session["branch_id"],
                product["id"]
            )).fetchone()

        return jsonify({
            "message": "Product added to this branch.",
            "product": result
        }), 201

    except errors.UniqueViolation:
        return error_response(
            "This barcode is already assigned to another product.",
            409
        )

    except Exception:
        app.logger.exception("Product create failed")
        return error_response("Could not add product.", 500)


@app.route("/api/products/<int:product_id>", methods=["PUT"])
@branch_roles("admin", "branch_manager", "inventory_manager")
def update_product(product_id):
    data = get_json_data()

    name = str(data.get("name", "")).strip()
    barcode = str(data.get("barcode") or "").strip() or None
    category = str(data.get("category") or "").strip() or None

    if not name or len(name) > 150:
        return error_response("Product name is required.")

    try:
        price = Decimal(str(data.get("price")))

        if not price.is_finite() or price < 0:
            raise ValueError

    except (InvalidOperation, ValueError, TypeError):
        return error_response("Enter a valid price.")

    try:
        with get_db() as conn:
            exists = conn.execute("""
                SELECT 1
                FROM branch_inventory
                WHERE branch_id=%s AND product_id=%s
            """, (
                session["branch_id"],
                product_id
            )).fetchone()

            if not exists:
                return error_response(
                    "Product is not available in this branch.",
                    404
                )

            # Name, barcode, category and price belong to the shared catalogue.
            # Updating them here updates the product across all branches.
            conn.execute("""
                UPDATE products
                SET name=%s,
                    barcode=%s,
                    category=%s,
                    price=%s
                WHERE id=%s
            """, (
                name,
                barcode,
                category,
                price,
                product_id
            ))

            row = conn.execute("""
                SELECT
                    p.id,
                    p.name,
                    p.barcode,
                    p.category,
                    p.price,
                    bi.quantity AS stock_quantity,
                    bi.minimum_stock
                FROM products p
                JOIN branch_inventory bi ON bi.product_id=p.id
                WHERE bi.branch_id=%s AND p.id=%s
            """, (
                session["branch_id"],
                product_id
            )).fetchone()

        return jsonify({
            "message": "Shared product details and price updated.",
            "product": row
        })

    except errors.UniqueViolation:
        return error_response(
            "Barcode already belongs to another product.",
            409
        )

    except Exception:
        app.logger.exception("Product update failed")
        return error_response("Could not update product.", 500)


@app.route("/api/products/<int:product_id>/stock", methods=["PATCH"])
@branch_roles("admin", "branch_manager", "inventory_manager")
def adjust_stock(product_id):
    data = get_json_data()
    action = data.get("action")

    if action not in ("add", "remove"):
        return error_response("Choose add or remove stock.")

    try:
        quantity = positive_integer(data.get("quantity"), "Quantity")
    except ValueError as e:
        return error_response(str(e))

    delta = quantity if action == "add" else -quantity

    with get_db() as conn:
        row = conn.execute("""
            UPDATE branch_inventory
            SET quantity=quantity+%s
            WHERE branch_id=%s
              AND product_id=%s
              AND quantity+%s>=0
            RETURNING quantity
        """, (
            delta,
            session["branch_id"],
            product_id,
            delta
        )).fetchone()

        if not row:
            exists = conn.execute("""
                SELECT quantity
                FROM branch_inventory
                WHERE branch_id=%s AND product_id=%s
            """, (
                session["branch_id"],
                product_id
            )).fetchone()

            if not exists:
                return error_response(
                    "Product is not available in this branch.",
                    404
                )

            return error_response(
                f"Insufficient stock. Available: {exists['quantity']}."
            )

    return jsonify({
        "message": "Branch stock updated.",
        "stock_quantity": row["quantity"]
    })


@app.route("/api/products/<int:product_id>", methods=["DELETE"])
@branch_roles("admin", "branch_manager", "inventory_manager")
def remove_product_from_branch(product_id):
    try:
        with get_db() as conn:
            row = conn.execute("""
                DELETE FROM branch_inventory
                WHERE branch_id=%s AND product_id=%s
                RETURNING product_id
            """, (
                session["branch_id"],
                product_id
            )).fetchone()

        if not row:
            return error_response(
                "Product not found in this branch.",
                404
            )

        return jsonify({
            "message": (
                "Product removed from this branch inventory. "
                "Chain catalogue and other branches are unchanged."
            )
        })

    except errors.ForeignKeyViolation:
        return error_response(
            "This product has transaction history and cannot be removed from branch inventory.",
            409
        )


@app.route("/api/customers")
@branch_required
def get_customers():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM customers ORDER BY id"
        ).fetchall()

    return jsonify(rows)


@app.route("/api/suppliers")
@branch_required
def get_suppliers():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM suppliers ORDER BY id"
        ).fetchall()

    return jsonify(rows)


@app.route("/api/sales")
@branch_required
def get_sales():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                s.id,
                b.name AS branch,
                s.total_amount,
                s.sale_date
            FROM sales s
            JOIN branches b ON s.branch_id=b.id
            WHERE s.branch_id=%s
            ORDER BY s.sale_date DESC
            LIMIT 200
        """, (session["branch_id"],)).fetchall()

    return jsonify(rows)


@app.route("/api/reports/daily")
@branch_required
def daily_report():
    with get_db() as conn:
        report = conn.execute("""
            SELECT
                COUNT(*) AS total_transactions,
                COALESCE(SUM(total_amount),0) AS total_sales
            FROM sales
            WHERE branch_id=%s
              AND sale_date::date=CURRENT_DATE
        """, (session["branch_id"],)).fetchone()

    return jsonify(report)


@app.route("/api/reports/sales")
@branch_required
def sales_report():
    from datetime import date, timedelta

    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")

    try:
        start = date.fromisoformat(start_date) if start_date else date.today()
        end = date.fromisoformat(end_date) if end_date else date.today()

        if start > end:
            return error_response("Start date cannot be after end date.")

        if (end - start).days > 366:
            return error_response(
                "Please select a date range of one year or less."
            )

    except (ValueError, TypeError):
        return error_response("Please provide valid report dates.")

    branch_id = session["branch_id"]
    end_exclusive = end + timedelta(days=1)

    with get_db() as conn:
        summary = conn.execute("""
            SELECT
                COUNT(*) AS total_transactions,
                COALESCE(SUM(total_amount),0) AS total_sales
            FROM sales
            WHERE branch_id=%s
              AND sale_date >= %s
              AND sale_date < %s
        """, (
            branch_id,
            start,
            end_exclusive
        )).fetchone()

        items = conn.execute("""
            SELECT
                s.id AS receipt_id,
                s.sale_date,
                COALESCE(c.full_name,'Walk-in customer') AS customer_name,
                COALESCE(c.phone,'-') AS customer_phone,
                p.name AS product_name,
                si.quantity,
                si.unit_price,
                si.subtotal
            FROM sales s
            JOIN sale_items si ON si.sale_id=s.id
            JOIN products p ON p.id=si.product_id
            LEFT JOIN customers c ON c.id=s.customer_id
            WHERE s.branch_id=%s
              AND s.sale_date >= %s
              AND s.sale_date < %s
            ORDER BY s.sale_date DESC,s.id DESC,si.id
        """, (
            branch_id,
            start,
            end_exclusive
        )).fetchall()

        branch = conn.execute(
            "SELECT name FROM branches WHERE id=%s",
            (branch_id,)
        ).fetchone()

    return jsonify({
        "branch": branch["name"] if branch else "FreshMart",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "total_transactions": summary["total_transactions"],
        "total_sales": summary["total_sales"],
        "items": items
    })


@app.route("/api/sales", methods=["POST"])
@branch_roles("admin", "branch_manager", "cashier")
def create_sale():
    data = get_json_data()
    items = data.get("items", [])
    branch_id = session["branch_id"]

    if not isinstance(items, list) or not items:
        return error_response("Add at least one product to the sale.")

    try:
        with get_db() as conn:
            with conn.transaction():
                customer_id = data.get("customer_id")

                if customer_id:
                    customer_id = positive_integer(
                        customer_id,
                        "Customer"
                    )

                    if not conn.execute(
                        "SELECT id FROM customers WHERE id=%s",
                        (customer_id,)
                    ).fetchone():
                        raise ValueError("Customer not found.")

                total = Decimal("0.00")
                prepared = []

                for item in items:
                    product_id = positive_integer(
                        item.get("product_id"),
                        "Product"
                    )

                    qty = positive_integer(
                        item.get("quantity"),
                        "Quantity"
                    )

                    # Always use the shared catalogue price.
                    # Lock only this branch's inventory row.
                    row = conn.execute("""
                        SELECT
                            p.id,
                            p.name,
                            p.price,
                            bi.quantity
                        FROM products p
                        JOIN branch_inventory bi
                            ON bi.product_id=p.id
                        WHERE p.id=%s
                          AND bi.branch_id=%s
                        FOR UPDATE OF bi
                    """, (
                        product_id,
                        branch_id
                    )).fetchone()

                    if not row:
                        raise ValueError(
                            "A selected product is not stocked by this branch."
                        )

                    if row["quantity"] < qty:
                        raise ValueError(
                            f"Insufficient stock for {row['name']}. "
                            f"Available: {row['quantity']}."
                        )

                    subtotal = row["price"] * qty
                    total += subtotal
                    prepared.append((row, qty, subtotal))

                sale = conn.execute("""
                    INSERT INTO sales(
                        branch_id,customer_id,total_amount
                    )
                    VALUES(%s,%s,%s)
                    RETURNING id
                """, (
                    branch_id,
                    customer_id,
                    total
                )).fetchone()

                for product, qty, subtotal in prepared:
                    # Store the price at the time of sale.
                    # Historical sale prices will not change if the catalogue
                    # price is edited later.
                    conn.execute("""
                        INSERT INTO sale_items(
                            sale_id,product_id,quantity,unit_price,subtotal
                        )
                        VALUES(%s,%s,%s,%s,%s)
                    """, (
                        sale["id"],
                        product["id"],
                        qty,
                        product["price"],
                        subtotal
                    ))

                    # Deduct stock from this branch only.
                    conn.execute("""
                        UPDATE branch_inventory
                        SET quantity=quantity-%s
                        WHERE branch_id=%s AND product_id=%s
                    """, (
                        qty,
                        branch_id,
                        product["id"]
                    ))

                if customer_id:
                    points = int(total // Decimal("1000"))

                    conn.execute("""
                        UPDATE customers
                        SET loyalty_points=loyalty_points+%s
                        WHERE id=%s
                    """, (
                        points,
                        customer_id
                    ))

        return jsonify({
            "message": "Sale completed successfully.",
            "sale_id": sale["id"],
            "total_amount": str(total)
        }), 201

    except ValueError as e:
        return error_response(str(e))

    except Exception:
        app.logger.exception("Sale failed")
        return error_response("Could not complete sale.", 500)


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
            "Something went wrong. Please try again later.",
            500
        )

    return "Something went wrong.", 500


if __name__ == "__main__":
    app.run(
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", 5000)),
        debug=False
    )
