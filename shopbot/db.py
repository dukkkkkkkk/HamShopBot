"""SQLite storage for products, carts, orders and per-server settings."""

from __future__ import annotations

import json
import sqlite3
import time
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
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    number         INTEGER,            -- per-server order number shown to people (#1, #2, ...)
    discount_code  TEXT,
    discount_cents INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS discounts (
    guild_id        INTEGER NOT NULL,
    code            TEXT    NOT NULL,   -- stored upper-case
    kind            TEXT    NOT NULL CHECK (kind IN ('percent', 'fixed')),
    value           INTEGER NOT NULL,   -- percent (1-100) or cents
    max_uses        INTEGER,            -- NULL = unlimited
    uses            INTEGER NOT NULL DEFAULT 0,
    min_order_cents INTEGER NOT NULL DEFAULT 0,
    expires_at      INTEGER,            -- unix timestamp, NULL = never
    once_per_user   INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, code)
);

-- The discount code a customer has applied to their cart.
CREATE TABLE IF NOT EXISTS cart_discounts (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    code     TEXT    NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS giveaways (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id         INTEGER NOT NULL,
    channel_id       INTEGER NOT NULL,
    message_id       INTEGER,
    host_id          INTEGER NOT NULL,
    prize            TEXT    NOT NULL,
    description      TEXT    NOT NULL DEFAULT '',
    winner_count     INTEGER NOT NULL,
    required_role_id INTEGER,
    ends_at          INTEGER NOT NULL,          -- unix timestamp
    status           TEXT    NOT NULL DEFAULT 'active',  -- active / ended / cancelled
    winner_ids       TEXT    NOT NULL DEFAULT '[]',      -- everyone picked, rerolls included
    image_name       TEXT,                      -- filename of the attached prize picture
    created_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS giveaway_entries (
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL,
    PRIMARY KEY (giveaway_id, user_id)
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
    "orders": {
        "number": "INTEGER",
        "discount_code": "TEXT",
        "discount_cents": "INTEGER NOT NULL DEFAULT 0",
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
        # Orders from before per-server numbering keep their old ID as their number.
        self.conn.execute("UPDATE orders SET number = id WHERE number IS NULL")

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
            self.conn.execute(
                "DELETE FROM cart_discounts WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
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

    # --------------------------------------------------------------- discounts

    @staticmethod
    def normalize_code(code: str) -> str:
        return code.strip().upper()

    def create_discount(
        self,
        guild_id: int,
        code: str,
        kind: str,
        value: int,
        max_uses: int | None = None,
        min_order_cents: int = 0,
        expires_at: int | None = None,
        once_per_user: bool = False,
    ) -> None:
        try:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO discounts (guild_id, code, kind, value, max_uses, min_order_cents,"
                    " expires_at, once_per_user) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        guild_id,
                        self.normalize_code(code),
                        kind,
                        value,
                        max_uses,
                        min_order_cents,
                        expires_at,
                        int(once_per_user),
                    ),
                )
        except sqlite3.IntegrityError:
            raise ValueError(f"A code called `{self.normalize_code(code)}` already exists.") from None

    def get_discount(self, guild_id: int, code: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM discounts WHERE guild_id = ? AND code = ?", (guild_id, self.normalize_code(code))
        ).fetchone()
        return dict(row) if row else None

    def list_discounts(self, guild_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM discounts WHERE guild_id = ? ORDER BY code", (guild_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_discount(self, guild_id: int, code: str) -> bool:
        code = self.normalize_code(code)
        with self.conn:
            cur = self.conn.execute("DELETE FROM discounts WHERE guild_id = ? AND code = ?", (guild_id, code))
            self.conn.execute("DELETE FROM cart_discounts WHERE guild_id = ? AND code = ?", (guild_id, code))
        return cur.rowcount > 0

    def get_cart_code(self, guild_id: int, user_id: int) -> str | None:
        row = self.conn.execute(
            "SELECT code FROM cart_discounts WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        ).fetchone()
        return row["code"] if row else None

    def set_cart_code(self, guild_id: int, user_id: int, code: str | None) -> None:
        with self.conn:
            if code is None:
                self.conn.execute(
                    "DELETE FROM cart_discounts WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
                )
            else:
                self.conn.execute(
                    "INSERT OR REPLACE INTO cart_discounts (guild_id, user_id, code) VALUES (?, ?, ?)",
                    (guild_id, user_id, self.normalize_code(code)),
                )

    def code_unusable_reason(self, discount: dict[str, Any] | None, user_id: int, code: str) -> str | None:
        """Why this code can't be used by this user at all (missing, expired, used up), else None."""
        if not discount:
            return f"`{self.normalize_code(code)}` isn't a valid code."
        if discount["expires_at"] is not None and discount["expires_at"] <= time.time():
            return f"`{discount['code']}` has expired."
        if discount["max_uses"] is not None and discount["uses"] >= discount["max_uses"]:
            return f"`{discount['code']}` has been used up."
        if discount["once_per_user"]:
            used = self.conn.execute(
                "SELECT 1 FROM orders WHERE guild_id = ? AND user_id = ? AND discount_code = ?"
                " AND status != 'cancelled' LIMIT 1",
                (discount["guild_id"], user_id, discount["code"]),
            ).fetchone()
            if used:
                return f"You've already used `{discount['code']}`."
        return None

    @staticmethod
    def discount_amount(discount: dict[str, Any], subtotal: int) -> int:
        if discount["kind"] == "percent":
            amount = (subtotal * discount["value"] + 50) // 100
        else:
            amount = discount["value"]
        return max(0, min(amount, subtotal))

    def cart_discount(self, guild_id: int, user_id: int, cart: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The applied code and what it takes off, or None if no code is applied.

        Returns {"code", "amount", "problem", "unusable"}. When there's a problem
        the amount is 0. "unusable" means the code can never work for this cart
        (expired, used up...) rather than e.g. the cart being too small.
        """
        code = self.get_cart_code(guild_id, user_id)
        if not code:
            return None
        discount = self.get_discount(guild_id, code)
        reason = self.code_unusable_reason(discount, user_id, code)
        if reason:
            return {"code": code, "amount": 0, "problem": reason, "unusable": True}
        subtotal = self.cart_total(cart)
        if subtotal < discount["min_order_cents"]:
            currency = self.currency(guild_id)
            need = format_price(discount["min_order_cents"] - subtotal, currency)
            return {
                "code": code,
                "amount": 0,
                "problem": f"Add **{need}** more to use `{code}` "
                f"(needs a {format_price(discount['min_order_cents'], currency)} order).",
                "unusable": False,
            }
        return {"code": code, "amount": self.discount_amount(discount, subtotal), "problem": None, "unusable": False}

    def _release_code(self, order: dict[str, Any]) -> None:
        if order.get("discount_code"):
            self.conn.execute(
                "UPDATE discounts SET uses = uses - 1 WHERE guild_id = ? AND code = ? AND uses > 0",
                (order["guild_id"], order["discount_code"]),
            )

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
        discount = self.cart_discount(guild_id, user_id, cart)
        if discount and discount["problem"]:
            if discount["unusable"]:
                self.set_cart_code(guild_id, user_id, None)
                raise CheckoutError(
                    f"{discount['problem']} I've removed it from your cart. "
                    "Press **Checkout** again to order without it."
                )
            raise CheckoutError(f"{discount['problem']} Or remove the code to check out without it.")

        items = [
            {
                "product_id": i["product_id"],
                "name": i["name"],
                "price_cents": i["price_cents"],
                "quantity": i["quantity"],
            }
            for i in cart
        ]
        subtotal = self.cart_total(cart)
        discount_cents = discount["amount"] if discount else 0
        code = discount["code"] if discount else None
        with self.conn:
            for item in cart:
                if item["stock"] is not None:
                    self.conn.execute(
                        "UPDATE products SET stock = stock - ? WHERE id = ?",
                        (item["quantity"], item["product_id"]),
                    )
            if code:
                self.conn.execute(
                    "UPDATE discounts SET uses = uses + 1 WHERE guild_id = ? AND code = ?", (guild_id, code)
                )
            number = self.conn.execute(
                "SELECT COALESCE(MAX(number), 0) + 1 FROM orders WHERE guild_id = ?", (guild_id,)
            ).fetchone()[0]
            cur = self.conn.execute(
                "INSERT INTO orders (guild_id, user_id, items_json, total_cents, number, discount_code,"
                " discount_cents) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (guild_id, user_id, json.dumps(items), subtotal - discount_cents, number, code, discount_cents),
            )
            self.conn.execute(
                "DELETE FROM cart_items WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
            self.conn.execute(
                "DELETE FROM cart_discounts WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
        return self.get_order(cur.lastrowid)

    def revert_checkout(self, order_id: int) -> None:
        """Undo a checkout (e.g. the ticket channel couldn't be created)."""
        order = self.get_order(order_id)
        if not order:
            return
        with self.conn:
            self._restock(order)
            self._release_code(order)
            for item in order["items"]:
                if self.get_product(item["product_id"]):
                    self.conn.execute(
                        "INSERT INTO cart_items (guild_id, user_id, product_id, quantity) VALUES (?, ?, ?, ?)"
                        " ON CONFLICT (guild_id, user_id, product_id)"
                        " DO UPDATE SET quantity = quantity + excluded.quantity",
                        (order["guild_id"], order["user_id"], item["product_id"], item["quantity"]),
                    )
            if order["discount_code"]:
                self.conn.execute(
                    "INSERT OR REPLACE INTO cart_discounts (guild_id, user_id, code) VALUES (?, ?, ?)",
                    (order["guild_id"], order["user_id"], order["discount_code"]),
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
        return self._order(row) if row else None

    def list_orders(self, guild_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM orders WHERE guild_id = ? ORDER BY id", (guild_id,)).fetchall()
        return [self._order(r) for r in rows]

    @staticmethod
    def _order(row: sqlite3.Row) -> dict[str, Any]:
        order = dict(row)
        order["items"] = json.loads(order.pop("items_json"))
        return order

    def set_order_channel(self, order_id: int, channel_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE orders SET channel_id = ? WHERE id = ?", (channel_id, order_id))

    def set_order_status(self, order_id: int, status: str) -> dict[str, Any] | None:
        """Change status. Cancelling a pending order puts its stock and code use back."""
        order = self.get_order(order_id)
        if not order:
            return None
        with self.conn:
            if status == "cancelled" and order["status"] == "pending":
                self._restock(order)
                self._release_code(order)
            self.conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        return self.get_order(order_id)

    def reset_orders(self, guild_id: int) -> list[dict[str, Any]]:
        """Delete every order in this server so numbering starts again at #1.

        Pending orders give their stock and discount-code uses back first.
        Returns the deleted orders (so their ticket channels can be cleaned up).
        """
        orders = self.list_orders(guild_id)
        with self.conn:
            for order in orders:
                if order["status"] == "pending":
                    self._restock(order)
                    self._release_code(order)
            self.conn.execute("DELETE FROM orders WHERE guild_id = ?", (guild_id,))
        return orders

    # --------------------------------------------------------------- giveaways

    def create_giveaway(
        self,
        guild_id: int,
        channel_id: int,
        host_id: int,
        prize: str,
        description: str,
        winner_count: int,
        ends_at: int,
        required_role_id: int | None = None,
        image_name: str | None = None,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO giveaways (guild_id, channel_id, host_id, prize, description, winner_count,"
                " ends_at, required_role_id, image_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, channel_id, host_id, prize, description, winner_count, ends_at, required_role_id, image_name),
            )
        return cur.lastrowid

    def set_giveaway_message(self, giveaway_id: int, message_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE giveaways SET message_id = ? WHERE id = ?", (message_id, giveaway_id))

    def delete_giveaway(self, giveaway_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM giveaways WHERE id = ?", (giveaway_id,))

    def get_giveaway(self, giveaway_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM giveaways WHERE id = ?", (giveaway_id,)).fetchone()
        return self._giveaway(row) if row else None

    def list_giveaways(self, guild_id: int, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.conn.execute(
                "SELECT * FROM giveaways WHERE guild_id = ? AND status = ? ORDER BY ends_at", (guild_id, status)
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM giveaways WHERE guild_id = ? ORDER BY id DESC", (guild_id,)
            ).fetchall()
        return [self._giveaway(r) for r in rows]

    def due_giveaways(self, now: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM giveaways WHERE status = 'active' AND ends_at <= ? ORDER BY ends_at", (now,)
        ).fetchall()
        return [self._giveaway(r) for r in rows]

    def _giveaway(self, row: sqlite3.Row) -> dict[str, Any]:
        giveaway = dict(row)
        giveaway["winner_ids"] = json.loads(giveaway["winner_ids"])
        giveaway["entries"] = self.conn.execute(
            "SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id = ?", (giveaway["id"],)
        ).fetchone()[0]
        return giveaway

    def add_entry(self, giveaway_id: int, user_id: int) -> bool:
        """Enter a user. Returns False if they were already entered."""
        with self.conn:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO giveaway_entries (giveaway_id, user_id) VALUES (?, ?)", (giveaway_id, user_id)
            )
        return cur.rowcount > 0

    def remove_entry(self, giveaway_id: int, user_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM giveaway_entries WHERE giveaway_id = ? AND user_id = ?", (giveaway_id, user_id)
            )
        return cur.rowcount > 0

    def entrant_ids(self, giveaway_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT user_id FROM giveaway_entries WHERE giveaway_id = ?", (giveaway_id,)
        ).fetchall()
        return [r["user_id"] for r in rows]

    def finish_giveaway(self, giveaway_id: int, status: str, winner_ids: list[int]) -> bool:
        """Mark an active giveaway ended/cancelled. False if it already wasn't active (no double draws)."""
        with self.conn:
            cur = self.conn.execute(
                "UPDATE giveaways SET status = ?, winner_ids = ?, ends_at = MIN(ends_at, ?)"
                " WHERE id = ? AND status = 'active'",
                (status, json.dumps(winner_ids), int(time.time()), giveaway_id),
            )
        return cur.rowcount > 0

    def add_winners(self, giveaway_id: int, new_winner_ids: list[int]) -> None:
        giveaway = self.get_giveaway(giveaway_id)
        with self.conn:
            self.conn.execute(
                "UPDATE giveaways SET winner_ids = ? WHERE id = ?",
                (json.dumps(giveaway["winner_ids"] + new_winner_ids), giveaway_id),
            )
