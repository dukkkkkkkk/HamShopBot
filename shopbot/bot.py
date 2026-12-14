from __future__ import annotations

import logging
import os
from pathlib import Path

import discord
from discord.ext import commands

from . import ui
from .db import Database

log = logging.getLogger(__name__)


class ShopBot(commands.Bot):
    def __init__(self, data_dir: Path, dev_guild_id: int | None = None) -> None:
        super().__init__(command_prefix=commands.when_mentioned, intents=discord.Intents.default())
        self.data_dir = data_dir
        self.dev_guild_id = dev_guild_id
        self.db = Database(data_dir / "shop.db")

    async def setup_hook(self) -> None:
        # Makes every shop button (even ones posted before a restart) clickable.
        self.add_dynamic_items(ui.ProductButton, ui.ShopButton, ui.OrderButton)
        await self.load_extension("shopbot.cogs.admin")
        await self.load_extension("shopbot.cogs.shop")
        await self.load_extension("shopbot.cogs.discounts")
        await self.load_extension("shopbot.cogs.orders")
        await self.load_extension("shopbot.cogs.giveaways")

        if self.dev_guild_id:
            guild = discord.Object(id=self.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Synced %d commands to guild %s", len(synced), self.dev_guild_id)
        else:
            synced = await self.tree.sync()
            log.info("Synced %d global commands (may take up to an hour to appear)", len(synced))

    async def on_ready(self) -> None:
        log.info("Logged in as %s (%s)", self.user, self.user.id)


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("DISCORD_TOKEN is not set. Copy .env.example to .env and fill it in.")
    guild_id = os.getenv("DEV_GUILD_ID", "").strip()
    data_dir = Path(os.getenv("DATA_DIR", "data"))

    bot = ShopBot(data_dir, int(guild_id) if guild_id else None)
    try:
        bot.run(token, root_logger=True)
    except discord.LoginFailure:
        raise SystemExit(
            "Discord rejected the bot token. Get a new one (Developer Portal → Bot → Reset Token) "
            "and update DISCORD_TOKEN in .env (on a VPS install: run `hamshop token`)."
        ) from None
