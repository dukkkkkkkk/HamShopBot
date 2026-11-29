"""Admin commands for discount codes."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from ..money import format_price, parse_price

if TYPE_CHECKING:
    from ..bot import ShopBot

CODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{2,32}$")


async def code_autocomplete(
    interaction: discord.Interaction[ShopBot], current: str
) -> list[app_commands.Choice[str]]:
    current = current.upper()
    return [
        app_commands.Choice(name=d["code"], value=d["code"])
        for d in interaction.client.db.list_discounts(interaction.guild_id)
        if current in d["code"]
    ][:25]


def describe(discount: dict, currency: str) -> str:
    if discount["kind"] == "percent":
        amount = f"{discount['value']}% off"
    else:
        amount = f"{format_price(discount['value'], currency)} off"
    parts = [f"**`{discount['code']}`** — {amount}"]
    if discount["max_uses"] is not None:
        parts.append(f"used {discount['uses']}/{discount['max_uses']}")
    else:
        parts.append(f"used {discount['uses']}×")
    if discount["min_order_cents"]:
        parts.append(f"min order {format_price(discount['min_order_cents'], currency)}")
    if discount["once_per_user"]:
        parts.append("once per customer")
    if discount["expires_at"] is not None:
        if discount["expires_at"] <= time.time():
            parts.append("**expired**")
        else:
            parts.append(f"expires <t:{discount['expires_at']}:R>")
    return " · ".join(parts)


class Discounts(commands.Cog):
    def __init__(self, bot: ShopBot) -> None:
        self.bot = bot

    discount = app_commands.Group(
        name="discount",
        description="Manage discount codes",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    @discount.command(name="create", description="Create a discount code customers can enter in their cart.")
    @app_commands.describe(
        code="The code customers type, e.g. SUMMER10 (letters, numbers, - and _)",
        type="Percentage off, or a fixed amount off",
        amount="How much off: e.g. 10 for 10%, or 2.50 for a fixed amount",
        max_uses="Total number of orders that can use it (empty = unlimited)",
        min_order="Only works on orders of at least this much, e.g. 5.00",
        expires_in_days="Stops working after this many days",
        once_per_customer="Each customer can only use it once",
    )
    @app_commands.choices(
        type=[
            app_commands.Choice(name="Percentage (%)", value="percent"),
            app_commands.Choice(name="Fixed amount", value="fixed"),
        ]
    )
    async def create(
        self,
        interaction: discord.Interaction[ShopBot],
        code: str,
        type: app_commands.Choice[str],
        amount: str,
        max_uses: app_commands.Range[int, 1, 1_000_000] | None = None,
        min_order: str | None = None,
        expires_in_days: app_commands.Range[int, 1, 3650] | None = None,
        once_per_customer: bool = False,
    ) -> None:
        db = self.bot.db
        currency = db.currency(interaction.guild_id)
        if not CODE_PATTERN.match(code.strip()):
            return await interaction.response.send_message(
                "❌ Codes must be 2–32 characters: letters, numbers, `-` and `_` only.", ephemeral=True
            )
        try:
            if type.value == "percent":
                text = amount.strip().rstrip("%").strip()
                if not text.isdigit() or not 1 <= int(text) <= 100:
                    raise ValueError("For a percentage, enter a whole number from 1 to 100, e.g. `10`.")
                value = int(text)
            else:
                value = parse_price(amount)
                if value <= 0:
                    raise ValueError("Amount must be more than 0.")
            min_cents = parse_price(min_order) if min_order else 0
        except ValueError as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)

        expires_at = int(time.time()) + expires_in_days * 86400 if expires_in_days else None
        try:
            db.create_discount(
                interaction.guild_id, code, type.value, value, max_uses, min_cents, expires_at, once_per_customer
            )
        except ValueError as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        created = db.get_discount(interaction.guild_id, code)
        await interaction.response.send_message(
            f"✅ Created {describe(created, currency)}\n"
            "Customers enter it with the **🏷️ Discount code** button in their cart.",
            ephemeral=True,
        )

    @discount.command(name="list", description="List all discount codes.")
    async def list_codes(self, interaction: discord.Interaction[ShopBot]) -> None:
        db = self.bot.db
        discounts = db.list_discounts(interaction.guild_id)
        if not discounts:
            return await interaction.response.send_message(
                "No discount codes yet. Make one with `/discount create`.", ephemeral=True
            )
        currency = db.currency(interaction.guild_id)
        embed = discord.Embed(
            title="🏷️ Discount codes",
            description="\n".join(describe(d, currency) for d in discounts)[:4000],
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discount.command(name="delete", description="Delete a discount code.")
    @app_commands.autocomplete(code=code_autocomplete)
    async def delete(self, interaction: discord.Interaction[ShopBot], code: str) -> None:
        if self.bot.db.delete_discount(interaction.guild_id, code):
            await interaction.response.send_message(f"🗑️ Deleted `{code.upper()}`.", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ No code called `{code.upper()}`.", ephemeral=True)


async def setup(bot: ShopBot) -> None:
    await bot.add_cog(Discounts(bot))
