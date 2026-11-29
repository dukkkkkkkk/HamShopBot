"""SQLite storage for products, carts, orders and per-server settings."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .money import format_price

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    guild_id           INTEGER PRIMARY KEY,
    staff_role_id      INTEGER,
    ticket_category_id INTEGER,
    log_channel_id     INTEGER,
    currency           TEXT NOT NULL DEFAULT '$',
    payment_info       TEXT,
    ping_role_id       INTEGER,
    min_order_cents    INTEGER NOT NULL DEFAULT 0,
    min_order_items    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    price_cents INTEGER NOT NULL,
    image_path  TEXT,
    image_url   TEXT,
    stock       INTEGER,            -- NULL means unlimited
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Every message where a product card has been posted, so edits can update them.
CREATE TABLE IF NOT EXISTS product_posts (
    message_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cart_items (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (guild_id, user_id, product_id)
);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    items_json  TEXT    NOT NULL,
    total_cents INTEGER NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'pending',
    channel_id  INTEGER,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SETTINGS_FIELDS = {
    "staff_role_id",
    "ticket_category_id",
    "log_channel_id",
    "currency",
    "payment_info",
    "ping_role_id",
    "min_order_cents",
    "min_order_items",
}

# Columns added after the first release. Existing databases get them on startup.
MIGRATIONS = {
    "settings": {
        "ping_role_id": "INTEGER",
        "min_order_cents": "INTEGER NOT NULL DEFAULT 0",
        "min_order_items": "INTEGER NOT NULL DEFAULT 0",
    },
}
PRODUCT_FIELDS = {"name", "description", "price_cents", "image_path", "image_url", "stock"}


class CheckoutError(Exception):
    """Raised when a cart can't be checked out (empty, out of stock, ...)."""


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        for table, columns in MIGRATIONS.items():
            existing = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
            for name, definition in columns.items():
                if name not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    # ---------------------------------------------------------------- settings

    def get_settings(self, guild_id: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM settings WHERE guild_id = ?", (guild_id,)).fetchone()
        if row:
            return dict(row)
        return {
            "guild_id": guild_id,
            "staff_role_id": None,
            "ticket_category_id": None,
            "log_channel_id": None,
            "currency": "$",
            "payment_info": None,
            "ping_role_id": None,
            "min_order_cents": 0,
            "min_order_items": 0,
        }

    def update_settings(self, guild_id: int, **fields: Any) -> None:
        unknown = set(fields) - SETTINGS_FIELDS
        if unknown:
            raise ValueError(f"Unknown settings: {unknown}")
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO settings (guild_id) VALUES (?)", (guild_id,))
            for key, value in fields.items():
                self.conn.execute(f"UPDATE settings SET {key} = ? WHERE guild_id = ?", (value, guild_id))

    def currency(self, guild_id: int) -> str:
        return self.get_settings(guild_id)["currency"]

    # ---------------------------------------------------------------- products

    def add_product(
        self,
        guild_id: int,
        name: str,
        description: str,
        price_cents: int,
        image_url: str | None = None,
        stock: int | None = None,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO products (guild_id, name, description, price_cents, image_url, stock)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, name, description, price_cents, image_url, stock),
            )
        return cur.lastrowid

    def update_product(self, product_id: int, **fields: Any) -> None:
        unknown = set(fields) - PRODUCT_FIELDS
        if unknown:
            raise ValueError(f"Unknown product fields: {unknown}")
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with self.conn:
            self.conn.execute(
                f"UPDATE products SET {assignments} WHERE id = ?", (*fields.values(), product_id)
            )

    def delete_product(self, product_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM products WHERE id = ?", (product_id,))

    def get_product(self, product_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return dict(row) if row else None

    def list_products(self, guild_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM products WHERE guild_id = ? ORDER BY id", (guild_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ---------------------------------------------------------- product posts

    def add_post(self, product_id: int, channel_id: int, message_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO product_posts (message_id, channel_id, product_id) VALUES (?, ?, ?)",
                (message_id, channel_id, product_id),
            )

    def get_posts(self, product_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM product_posts WHERE product_id = ?", (product_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def remove_post(self, message_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM product_posts WHERE message_id = ?", (message_id,))

    # -------------------------------------------------------------------- cart

    def get_cart_quantity(self, guild_id: int, user_id: int, product_id: int) -> int:
        row = self.conn.execute(
            "SELECT quantity FROM cart_items WHERE guild_id = ? AND user_id = ? AND product_id = ?",
            (guild_id, user_id, product_id),
        ).fetchone()
        return row["quantity"] if row else 0

    def set_cart_quantity(self, guild_id: int, user_id: int, product_id: int, quantity: int) -> None:
        with self.conn:
            if quantity <= 0:
                self.conn.execute(
                    "DELETE FROM cart_items WHERE guild_id = ? AND user_id = ? AND product_id = ?",
                    (guild_id, user_id, product_id),
                )
            else:
                self.conn.execute(
                    "INSERT INTO cart_items (guild_id, user_id, product_id, quantity) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT (guild_id, user_id, product_id) DO UPDATE SET quantity = excluded.quantity",
                    (guild_id, user_id, product_id, quantity),
                )

    def get_cart(self, guild_id: int, user_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT c.product_id, c.quantity, p.name, p.price_cents, p.stock"
            " FROM cart_items c JOIN products p ON p.id = c.product_id"
            " WHERE c.guild_id = ? AND c.user_id = ? ORDER BY p.id",
            (guild_id, user_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def clear_cart(self, guild_id: int, user_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "DELETE FROM cart_items WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )

    def minimum_problem(self, guild_id: int, cart: list[dict[str, Any]]) -> str | None:
        """Explain why the cart is below the server's minimum order, or None if it's fine."""
        settings = self.get_settings(guild_id)
        currency = settings["currency"]
        total = self.cart_total(cart)
        items = sum(i["quantity"] for i in cart)
        if total < settings["min_order_cents"]:
            return (
                f"The minimum order is **{format_price(settings['min_order_cents'], currency)}**. "
                f"Add **{format_price(settings['min_order_cents'] - total, currency)}** more to check out."
            )
        if items < settings["min_order_items"]:
            missing = settings["min_order_items"] - items
            return (
                f"The minimum order is **{settings['min_order_items']} items**. "
                f"Add **{missing}** more item{'s' if missing != 1 else ''} to check out."
            )
        return None

    @staticmethod
    def cart_total(cart: list[dict[str, Any]]) -> int:
        return sum(item["price_cents"] * item["quantity"] for item in cart)

    # ------------------------------------------------------------------ orders

    def checkout(self, guild_id: int, user_id: int) -> dict[str, Any]:
        """Turn the user's cart into a pending order, reserving stock. All-or-nothing."""
        cart = self.get_cart(guild_id, user_id)
        if not cart:
            raise CheckoutError("Your cart is empty.")
        problem = self.minimum_problem(guild_id, cart)
        if problem:
            raise CheckoutError(problem)
        for item in cart:
            if item["stock"] is not None and item["quantity"] > item["stock"]:
                left = item["stock"]
                raise CheckoutError(
                    f"Only **{left}** of **{item['name']}** left in stock. "
                    "Lower the amount in your cart and try again."
                )
        items = [
            {
                "product_id": i["product_id"],
                "name": i["name"],
                "price_cents": i["price_cents"],
                "quantity": i["quantity"],
            }
            for i in cart
        ]
        total = self.cart_total(cart)
        with self.conn:
            for item in cart:
                if item["stock"] is not None:
                    self.conn.execute(
                        "UPDATE products SET stock = stock - ? WHERE id = ?",
                        (item["quantity"], item["product_id"]),
                    )
            cur = self.conn.execute(
                "INSERT INTO orders (guild_id, user_id, items_json, total_cents) VALUES (?, ?, ?, ?)",
                (guild_id, user_id, json.dumps(items), total),
            )
            self.conn.execute(
                "DELETE FROM cart_items WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
        return self.get_order(cur.lastrowid)

    def revert_checkout(self, order_id: int) -> None:
        """Undo a checkout (e.g. the ticket channel couldn't be created)."""
        order = self.get_order(order_id)
        if not order:
            return
        with self.conn:
            self._restock(order)
            for item in order["items"]:
                if self.get_product(item["product_id"]):
                    self.conn.execute(
                        "INSERT INTO cart_items (guild_id, user_id, product_id, quantity) VALUES (?, ?, ?, ?)"
                        " ON CONFLICT (guild_id, user_id, product_id)"
                        " DO UPDATE SET quantity = quantity + excluded.quantity",
                        (order["guild_id"], order["user_id"], item["product_id"], item["quantity"]),
                    )
            self.conn.execute("DELETE FROM orders WHERE id = ?", (order_id,))

    def _restock(self, order: dict[str, Any]) -> None:
        for item in order["items"]:
            self.conn.execute(
                "UPDATE products SET stock = stock + ? WHERE id = ? AND stock IS NOT NULL",
                (item["quantity"], item["product_id"]),
            )

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not row:
            return None
        order = dict(row)
        order["items"] = json.loads(order.pop("items_json"))
        return order

    def set_order_channel(self, order_id: int, channel_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE orders SET channel_id = ? WHERE id = ?", (channel_id, order_id))

    def set_order_status(self, order_id: int, status: str) -> dict[str, Any] | None:
        """Change status. Cancelling a pending order puts its stock back."""
        order = self.get_order(order_id)
        if not order:
            return None
        with self.conn:
            if status == "cancelled" and order["status"] == "pending":
                self._restock(order)
            self.conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        return self.get_order(order_id)
