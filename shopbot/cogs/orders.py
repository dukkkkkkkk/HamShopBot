"""Admin commands for orders."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import posting

if TYPE_CHECKING:
    from ..bot import ShopBot


class ConfirmReset(discord.ui.View):
    def __init__(self, bot: ShopBot, owner_id: int, delete_channels: bool) -> None:
        super().__init__(timeout=60)
        self.bot = bot
        self.owner_id = owner_id
        self.delete_channels = delete_channels

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    @discord.ui.button(label="Yes, reset orders", style=discord.ButtonStyle.danger, emoji="⚠️")
    async def confirm(self, interaction: discord.Interaction[ShopBot], button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="Resetting…", view=None)
        db = self.bot.db
        guild = interaction.guild
        orders = db.reset_orders(guild.id)

        deleted_channels = 0
        if self.delete_channels:
            for order in orders:
                channel = guild.get_channel(order["channel_id"]) if order["channel_id"] else None
                if channel is None or channel.id == interaction.channel_id:
                    continue
                try:
                    await channel.delete(reason=f"Orders reset by {interaction.user}")
                    deleted_channels += 1
                except discord.HTTPException:
                    pass

        # Pending orders gave their stock back, so update the product cards.
        restocked = {i["product_id"] for o in orders if o["status"] == "pending" for i in o["items"]}
        for product_id in restocked:
            product = db.get_product(product_id)
            if product and product["stock"] is not None:
                await posting.refresh_posts(self.bot, product)

        lines = [f"✅ Deleted **{len(orders)}** order(s). The next order will be **#1**."]
        if self.delete_channels:
            lines.append(f"Removed {deleted_channels} order channel(s).")
        if restocked:
            lines.append("Stock and discount-code uses from unfinished orders were given back.")
        await interaction.edit_original_response(content="\n".join(lines))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="Reset cancelled. Nothing was changed.", view=None)


class Orders(commands.Cog):
    def __init__(self, bot: ShopBot) -> None:
        self.bot = bot

    orders = app_commands.Group(
        name="orders",
        description="Manage orders",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    @orders.command(
        name="reset", description="Delete ALL orders so order numbers start again at #1 (for testing)."
    )
    @app_commands.describe(delete_ticket_channels="Also delete the order ticket channels (default: yes)")
    async def reset(self, interaction: discord.Interaction[ShopBot], delete_ticket_channels: bool = True) -> None:
        orders = self.bot.db.list_orders(interaction.guild_id)
        if not orders:
            return await interaction.response.send_message(
                "There are no orders. The next order will be **#1**.", ephemeral=True
            )
        pending = sum(1 for o in orders if o["status"] == "pending")
        text = (
            f"⚠️ This permanently deletes **all {len(orders)} order(s)** in this server "
            f"({pending} still pending) and starts numbering again at **#1**."
        )
        if delete_ticket_channels:
            text += "\nTheir order ticket channels will be deleted too."
        if pending:
            text += "\nStock and discount-code uses held by pending orders will be given back."
        await interaction.response.send_message(
            text, view=ConfirmReset(self.bot, interaction.user.id, delete_ticket_channels), ephemeral=True
        )


async def setup(bot: ShopBot) -> None:
    await bot.add_cog(Orders(bot))
