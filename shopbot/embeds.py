"""Builders for the embeds the bot sends."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import discord

from .money import format_price

STATUS_LABELS = {
    "pending": "🕒 Awaiting payment",
    "completed": "✅ Completed",
    "cancelled": "❌ Cancelled",
}
STATUS_COLORS = {
    "pending": discord.Color.orange(),
    "completed": discord.Color.green(),
    "cancelled": discord.Color.red(),
}


def image_filename(product: dict[str, Any]) -> str | None:
    if not product.get("image_path"):
        return None
    return f"product_{product['id']}{Path(product['image_path']).suffix}"


def product_embed(product: dict[str, Any], currency: str) -> discord.Embed:
    """The product card: name, description, price and a big image."""
    embed = discord.Embed(title=product["name"], description=product["description"] or None)
    embed.add_field(name="Price", value=format_price(product["price_cents"], currency), inline=False)
    stock = product["stock"]
    if stock is not None:
        embed.add_field(name="Stock", value=f"{stock} left" if stock > 0 else "Out of stock", inline=False)

    filename = image_filename(product)
    if filename and Path(product["image_path"]).exists():
        embed.set_image(url=f"attachment://{filename}")
    elif product.get("image_url"):
        embed.set_image(url=product["image_url"])
    return embed


def product_file(product: dict[str, Any]) -> discord.File | None:
    """The uploaded image to attach alongside product_embed, if there is one."""
    filename = image_filename(product)
    if filename and Path(product["image_path"]).exists():
        return discord.File(product["image_path"], filename=filename)
    return None


def cart_embed(
    cart: list[dict[str, Any]],
    currency: str,
    user: discord.abc.User,
    minimum_note: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(title="🛒 Your cart", color=discord.Color.blurple())
    embed.set_author(name=user.display_name, icon_url=user.display_avatar.url)
    if not cart:
        embed.description = "Your cart is empty. Press **Add one** on a product to get started."
        return embed

    lines = []
    total = 0
    for item in cart:
        line_total = item["price_cents"] * item["quantity"]
        total += line_total
        lines.append(
            f"**{item['quantity']}×** {item['name']} — {format_price(line_total, currency)}"
        )
    embed.description = _truncate("\n".join(lines), 4000)
    embed.add_field(name="Total", value=f"**{format_price(total, currency)}**")
    if minimum_note:
        embed.add_field(name="⚠️ Minimum order", value=minimum_note, inline=False)
    return embed


def order_embed(
    order: dict[str, Any], currency: str, payment_info: str | None = None
) -> discord.Embed:
    status = order["status"]
    embed = discord.Embed(
        title=f"Order #{order['id']}",
        color=STATUS_COLORS.get(status, discord.Color.greyple()),
    )
    lines = [
        f"**{i['quantity']}×** {i['name']} — {format_price(i['price_cents'] * i['quantity'], currency)}"
        for i in order["items"]
    ]
    embed.description = _truncate("\n".join(lines), 4000)
    embed.add_field(name="Total", value=f"**{format_price(order['total_cents'], currency)}**")
    embed.add_field(name="Customer", value=f"<@{order['user_id']}>")
    embed.add_field(name="Status", value=STATUS_LABELS.get(status, status))
    if payment_info and status == "pending":
        embed.add_field(name="How to pay", value=_truncate(payment_info, 1024), inline=False)
    embed.set_footer(text=f"Placed {order['created_at']} UTC")
    return embed


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
