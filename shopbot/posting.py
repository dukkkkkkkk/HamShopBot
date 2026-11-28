"""Posting product cards and keeping already-posted cards in sync."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import discord

from . import embeds, ui

if TYPE_CHECKING:
    from .bot import ShopBot

log = logging.getLogger(__name__)


async def post_product(
    bot: ShopBot, channel: discord.abc.Messageable, product: dict[str, Any]
) -> discord.Message:
    currency = bot.db.currency(product["guild_id"])
    kwargs: dict[str, Any] = {
        "embed": embeds.product_embed(product, currency),
        "view": ui.product_view(product["id"]),
    }
    file = embeds.product_file(product)
    if file:
        kwargs["file"] = file
    message = await channel.send(**kwargs)
    bot.db.add_post(product["id"], message.channel.id, message.id)
    return message


async def refresh_posts(bot: ShopBot, product: dict[str, Any], image_changed: bool = False) -> None:
    """Re-render every posted card for this product (after an edit or stock change)."""
    currency = bot.db.currency(product["guild_id"])
    for post in bot.db.get_posts(product["id"]):
        channel = bot.get_channel(post["channel_id"])
        if channel is None:
            bot.db.remove_post(post["message_id"])
            continue
        message = channel.get_partial_message(post["message_id"])
        kwargs: dict[str, Any] = {"embed": embeds.product_embed(product, currency)}
        if image_changed:
            file = embeds.product_file(product)
            kwargs["attachments"] = [file] if file else []
        try:
            await message.edit(**kwargs)
        except discord.NotFound:
            bot.db.remove_post(post["message_id"])
        except discord.HTTPException:
            log.warning("Couldn't update product card %s", post["message_id"], exc_info=True)


async def delete_posts(bot: ShopBot, product_id: int) -> None:
    for post in bot.db.get_posts(product_id):
        channel = bot.get_channel(post["channel_id"])
        if channel is not None:
            try:
                await channel.get_partial_message(post["message_id"]).delete()
            except discord.HTTPException:
                pass
        bot.db.remove_post(post["message_id"])


async def log_order(bot: ShopBot, order: dict[str, Any], note: str) -> None:
    """Send an order update to the configured log channel, if any."""
    settings = bot.db.get_settings(order["guild_id"])
    if not settings["log_channel_id"]:
        return
    channel = bot.get_channel(settings["log_channel_id"])
    if not isinstance(channel, discord.abc.Messageable):
        return
    try:
        await channel.send(
            content=note,
            embed=embeds.order_embed(order, settings["currency"]),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning("Couldn't write to log channel %s", settings["log_channel_id"], exc_info=True)
