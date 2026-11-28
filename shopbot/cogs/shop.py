"""Commands for customers."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import ui

if TYPE_CHECKING:
    from ..bot import ShopBot


class Shop(commands.Cog):
    def __init__(self, bot: ShopBot) -> None:
        self.bot = bot

    @app_commands.command(name="cart", description="View your cart and check out.")
    @app_commands.guild_only()
    async def cart(self, interaction: discord.Interaction[ShopBot]) -> None:
        await ui.show_cart(interaction)


async def setup(bot: ShopBot) -> None:
    await bot.add_cog(Shop(bot))
