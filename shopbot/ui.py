"""Buttons and modals.

All buttons are DynamicItems: the product/order ID lives in the button's
custom_id, so they keep working after the bot restarts.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any

import discord

from . import embeds, posting
from .db import CheckoutError
from .money import format_price

if TYPE_CHECKING:
    from .bot import ShopBot

log = logging.getLogger(__name__)

MAX_QUANTITY = 999


def is_staff(member: discord.Member, settings: dict[str, Any]) -> bool:
    if member.guild_permissions.manage_guild:
        return True
    role_id = settings.get("staff_role_id")
    return role_id is not None and any(r.id == role_id for r in member.roles)


def get_role(guild: discord.Guild, role_id: int | None) -> discord.Role | None:
    return guild.get_role(role_id) if role_id else None


async def reply(interaction: discord.Interaction, content: str, **kwargs: Any) -> None:
    """Ephemeral reply that works whether or not we've already responded."""
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=True, **kwargs)
    else:
        await interaction.response.send_message(content, ephemeral=True, **kwargs)


# --------------------------------------------------------------------------- views


def product_view(product_id: int) -> discord.ui.View:
    """The four buttons under each product card."""
    view = discord.ui.View(timeout=None)
    for action in ("add", "remove", "multi", "clear"):
        view.add_item(ProductButton(action, product_id))
    return view


def cart_panel_view() -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(ShopButton("cart"))
    return view


def cart_view(has_items: bool, has_code: bool = False) -> discord.ui.View | None:
    if not has_items:
        return None
    view = discord.ui.View(timeout=None)
    view.add_item(ShopButton("checkout"))
    view.add_item(ShopButton("code"))
    if has_code:
        view.add_item(ShopButton("uncode"))
    view.add_item(ShopButton("empty"))
    return view


def render_cart(
    interaction: discord.Interaction[ShopBot],
) -> tuple[discord.Embed, discord.ui.View | None]:
    """The user's cart embed plus its buttons."""
    db = interaction.client.db
    guild_id, user = interaction.guild_id, interaction.user
    cart = db.get_cart(guild_id, user.id)
    discount = db.cart_discount(guild_id, user.id, cart) if cart else None
    embed = embeds.cart_embed(
        cart,
        db.currency(guild_id),
        user,
        minimum_note=db.minimum_problem(guild_id, cart) if cart else None,
        discount=discount,
    )
    return embed, cart_view(bool(cart), has_code=discount is not None)


def order_view(order_id: int, status: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    if status == "pending":
        view.add_item(OrderButton("complete", order_id))
        view.add_item(OrderButton("cancel", order_id))
    view.add_item(OrderButton("close", order_id))
    return view


# ------------------------------------------------------------------ product buttons

PRODUCT_BUTTONS = {
    #  action: (label, emoji, style, row)
    "add": ("Add one", "➕", discord.ButtonStyle.success, 0),
    "remove": ("Remove one", "➖", discord.ButtonStyle.danger, 0),
    "multi": ("Add multiple", "➕", discord.ButtonStyle.success, 1),
    "clear": ("Remove all", "🗑️", discord.ButtonStyle.danger, 1),
}


class ProductButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"shop:p:(?P<action>add|remove|multi|clear):(?P<pid>[0-9]+)",
):
    def __init__(self, action: str, product_id: int) -> None:
        label, emoji, style, row = PRODUCT_BUTTONS[action]
        super().__init__(
            discord.ui.Button(
                label=label,
                emoji=emoji,
                style=style,
                row=row,
                custom_id=f"shop:p:{action}:{product_id}",
            )
        )
        self.action = action
        self.product_id = product_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match[str]
    ) -> ProductButton:
        return cls(match["action"], int(match["pid"]))

    async def callback(self, interaction: discord.Interaction[ShopBot]) -> None:
        db = interaction.client.db
        product = db.get_product(self.product_id)
        if not product or product["guild_id"] != interaction.guild_id:
            return await reply(interaction, "❌ This product is no longer available.")

        if self.action == "multi":
            return await interaction.response.send_modal(QuantityModal(product))

        current = db.get_cart_quantity(interaction.guild_id, interaction.user.id, product["id"])
        name = product["name"]

        if self.action == "add":
            await change_quantity(interaction, product, current + 1, f"✅ Added **1× {name}** to your cart.")
        elif current == 0:
            await reply(interaction, f"**{name}** isn't in your cart.", view=cart_panel_view())
        elif self.action == "remove":
            await change_quantity(interaction, product, current - 1, f"➖ Removed **1× {name}** from your cart.")
        else:  # clear
            await change_quantity(interaction, product, 0, f"🗑️ Removed all **{name}** from your cart.")


class QuantityModal(discord.ui.Modal):
    quantity = discord.ui.TextInput(label="How many?", placeholder="e.g. 5", min_length=1, max_length=4)

    def __init__(self, product: dict[str, Any]) -> None:
        title = f"Add {product['name']}"
        super().__init__(title=title if len(title) <= 45 else title[:44] + "…")
        self.product_id = product["id"]

    async def on_submit(self, interaction: discord.Interaction[ShopBot]) -> None:
        try:
            amount = int(self.quantity.value.strip())
        except ValueError:
            amount = 0
        if not 1 <= amount <= MAX_QUANTITY:
            return await reply(interaction, f"❌ Enter a whole number from 1 to {MAX_QUANTITY}.")

        db = interaction.client.db
        product = db.get_product(self.product_id)
        if not product:
            return await reply(interaction, "❌ This product is no longer available.")
        current = db.get_cart_quantity(interaction.guild_id, interaction.user.id, product["id"])
        await change_quantity(
            interaction, product, current + amount, f"✅ Added **{amount}× {product['name']}** to your cart."
        )


async def change_quantity(
    interaction: discord.Interaction[ShopBot], product: dict[str, Any], new_quantity: int, message: str
) -> None:
    db = interaction.client.db
    if new_quantity > MAX_QUANTITY:
        return await reply(interaction, f"❌ You can have at most {MAX_QUANTITY} of one item in your cart.")
    stock = product["stock"]
    if stock is not None and new_quantity > stock:
        if stock <= 0:
            return await reply(interaction, f"❌ **{product['name']}** is out of stock.")
        return await reply(interaction, f"❌ Only **{stock}** of **{product['name']}** left in stock.")

    db.set_cart_quantity(interaction.guild_id, interaction.user.id, product["id"], new_quantity)
    cart = db.get_cart(interaction.guild_id, interaction.user.id)
    currency = db.currency(interaction.guild_id)
    total = format_price(db.cart_total(cart), currency)
    count = sum(i["quantity"] for i in cart)
    await reply(
        interaction,
        f"{message}\nCart: **{count}** item{'s' if count != 1 else ''} · **{total}**",
        view=cart_panel_view(),
    )


# --------------------------------------------------------------------- cart buttons

SHOP_BUTTONS = {
    "cart": ("View cart", "🛒", discord.ButtonStyle.primary),
    "checkout": ("Checkout", "💳", discord.ButtonStyle.success),
    "code": ("Discount code", "🏷️", discord.ButtonStyle.secondary),
    "uncode": ("Remove code", "✖️", discord.ButtonStyle.secondary),
    "empty": ("Empty cart", "🗑️", discord.ButtonStyle.danger),
}


class ShopButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"shop:(?P<action>cart|checkout|code|uncode|empty)",
):
    def __init__(self, action: str) -> None:
        label, emoji, style = SHOP_BUTTONS[action]
        super().__init__(
            discord.ui.Button(label=label, emoji=emoji, style=style, custom_id=f"shop:{action}")
        )
        self.action = action

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match[str]
    ) -> ShopButton:
        return cls(match["action"])

    async def callback(self, interaction: discord.Interaction[ShopBot]) -> None:
        if self.action == "cart":
            await show_cart(interaction)
        elif self.action == "checkout":
            await checkout(interaction)
        elif self.action == "code":
            await interaction.response.send_modal(DiscountModal())
        else:
            # "uncode" and "empty" only appear on the user's own private cart message,
            # so update that message in place.
            db = interaction.client.db
            if self.action == "uncode":
                db.set_cart_code(interaction.guild_id, interaction.user.id, None)
            else:
                db.clear_cart(interaction.guild_id, interaction.user.id)
            embed, view = render_cart(interaction)
            await interaction.response.edit_message(embed=embed, view=view)


class DiscountModal(discord.ui.Modal, title="Discount code"):
    code = discord.ui.TextInput(label="Enter your code", placeholder="e.g. SUMMER10", min_length=1, max_length=32)

    async def on_submit(self, interaction: discord.Interaction[ShopBot]) -> None:
        db = interaction.client.db
        code = db.normalize_code(self.code.value)
        reason = db.code_unusable_reason(db.get_discount(interaction.guild_id, code), interaction.user.id, code)
        if reason:
            return await reply(interaction, f"❌ {reason}")
        db.set_cart_code(interaction.guild_id, interaction.user.id, code)
        embed, view = render_cart(interaction)
        await interaction.response.edit_message(embed=embed, view=view)


async def show_cart(interaction: discord.Interaction[ShopBot]) -> None:
    embed, view = render_cart(interaction)
    if view:
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def checkout(interaction: discord.Interaction[ShopBot]) -> None:
    """Turn the cart into an order and open a private ticket channel for it."""
    bot = interaction.client
    db = bot.db
    guild = interaction.guild
    member = interaction.user
    await interaction.response.defer(ephemeral=True, thinking=True)

    try:
        order = db.checkout(guild.id, member.id)
    except CheckoutError as e:
        return await interaction.followup.send(f"❌ {e}", ephemeral=True)

    settings = db.get_settings(guild.id)
    try:
        channel = await create_ticket_channel(guild, member, order["number"], settings)
    except discord.HTTPException:
        log.exception("Couldn't create ticket channel for order %s", order["id"])
        db.revert_checkout(order["id"])
        return await interaction.followup.send(
            "❌ I couldn't create your order channel. Ask a server admin to make sure I have "
            "the **Manage Channels** permission. Your cart has been kept.",
            ephemeral=True,
        )

    db.set_order_channel(order["id"], channel.id)
    currency = settings["currency"]
    # Ping the chosen order role, or the staff role if no order role is set.
    ping_role = get_role(guild, settings["ping_role_id"]) or get_role(guild, settings["staff_role_id"])
    pings = member.mention + (f" {ping_role.mention}" if ping_role else "")
    await channel.send(
        content=f"{pings} — new order! Staff will be with you shortly.",
        embed=embeds.order_embed(order, currency, settings["payment_info"]),
        view=order_view(order["id"], order["status"]),
        allowed_mentions=discord.AllowedMentions(users=True, roles=True),
    )
    await interaction.followup.send(
        f"✅ Order **#{order['number']}** placed! Continue in {channel.mention}.", ephemeral=True
    )
    await posting.log_order(bot, order, f"🛒 New order by {member.mention} in {channel.mention}")
    for item in order["items"]:
        product = db.get_product(item["product_id"])
        if product and product["stock"] is not None:
            await posting.refresh_posts(bot, product)


async def create_ticket_channel(
    guild: discord.Guild, member: discord.Member, order_number: int, settings: dict[str, Any]
) -> discord.TextChannel:
    overwrites: dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        member: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, attach_files=True, read_message_history=True
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, embed_links=True, read_message_history=True
        ),
    }
    # Staff and the order ping role can see every ticket (a ping is useless if they can't open it).
    for role_id in (settings["staff_role_id"], settings["ping_role_id"]):
        role = get_role(guild, role_id)
        if role:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, attach_files=True, read_message_history=True
            )
    category = guild.get_channel(settings["ticket_category_id"]) if settings["ticket_category_id"] else None
    if not isinstance(category, discord.CategoryChannel):
        category = None
    name = f"order-{order_number}-{member.name}"[:100]
    return await guild.create_text_channel(
        name,
        category=category,
        overwrites=overwrites,
        topic=f"Order #{order_number} for {member} ({member.id})",
        reason=f"Order #{order_number}",
    )


# -------------------------------------------------------------------- order buttons

ORDER_BUTTONS = {
    "complete": ("Mark completed", "✅", discord.ButtonStyle.success),
    "cancel": ("Cancel order", "❌", discord.ButtonStyle.danger),
    "close": ("Close ticket", "🔒", discord.ButtonStyle.secondary),
}


class OrderButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"order:(?P<action>complete|cancel|close):(?P<oid>[0-9]+)",
):
    def __init__(self, action: str, order_id: int) -> None:
        label, emoji, style = ORDER_BUTTONS[action]
        super().__init__(
            discord.ui.Button(label=label, emoji=emoji, style=style, custom_id=f"order:{action}:{order_id}")
        )
        self.action = action
        self.order_id = order_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match[str]
    ) -> OrderButton:
        return cls(match["action"], int(match["oid"]))

    async def callback(self, interaction: discord.Interaction[ShopBot]) -> None:
        bot = interaction.client
        db = bot.db
        settings = db.get_settings(interaction.guild_id)
        if not is_staff(interaction.user, settings):
            return await reply(interaction, "❌ Only staff can do that.")
        order = db.get_order(self.order_id)
        if order and order["guild_id"] != interaction.guild_id:
            order = None

        if self.action == "close":
            # Works even if the order was deleted (e.g. by /orders reset), so old tickets can be cleaned up.
            await interaction.response.send_message("🔒 Closing this ticket in 5 seconds…")
            if order:
                await posting.log_order(bot, order, f"🔒 Ticket closed by {interaction.user.mention}")
            await asyncio.sleep(5)
            try:
                await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
            except discord.HTTPException:
                await interaction.followup.send("❌ I couldn't delete this channel (missing Manage Channels?).")
            return

        if not order:
            return await reply(interaction, "❌ This order no longer exists.")
        if order["status"] != "pending":
            return await reply(interaction, f"This order is already **{order['status']}**.")

        new_status = "completed" if self.action == "complete" else "cancelled"
        order = db.set_order_status(order["id"], new_status)
        await interaction.response.edit_message(
            embed=embeds.order_embed(order, settings["currency"], settings["payment_info"]),
            view=order_view(order["id"], order["status"]),
        )
        verb = "completed" if new_status == "completed" else "cancelled"
        await interaction.followup.send(f"Order **#{order['number']}** {verb} by {interaction.user.mention}.")
        await posting.log_order(bot, order, f"Order {verb} by {interaction.user.mention}")
        if new_status == "cancelled":
            for item in order["items"]:
                product = db.get_product(item["product_id"])
                if product and product["stock"] is not None:
                    await posting.refresh_posts(bot, product)
