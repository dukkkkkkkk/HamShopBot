"""Giveaways: timed posts with an Enter button; winners are drawn automatically.

Everything is stored in the database, so giveaways keep running across restarts
(one that was due while the bot was offline ends as soon as it's back).
"""

from __future__ import annotations

import io
import logging
import re
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

if TYPE_CHECKING:
    from ..bot import ShopBot

log = logging.getLogger(__name__)

MIN_DURATION = 60
MAX_DURATION = 60 * 86400
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
UNIT_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> int:
    """'1h30m', '2d', '45 minutes', '1 week' -> seconds. Raises ValueError."""
    cleaned = text.strip().lower()
    parts = re.findall(r"(\d+)\s*([a-z]+)", cleaned)
    if not parts or re.sub(r"(\d+)\s*([a-z]+)", "", cleaned).strip(" ,and"):
        raise ValueError(f"I don't understand `{text}`. Try something like `30m`, `2h`, `1d` or `1d12h`.")
    total = 0
    for amount, unit in parts:
        key = "m" if unit.startswith("min") else unit[0]
        if key not in UNIT_SECONDS or unit.startswith("mo"):
            raise ValueError(f"Unknown time unit `{unit}`. Use m (minutes), h (hours), d (days) or w (weeks).")
        total += int(amount) * UNIT_SECONDS[key]
    if not MIN_DURATION <= total <= MAX_DURATION:
        raise ValueError("A giveaway must last between 1 minute and 60 days.")
    return total


def draw_winners(entrants: list[int], count: int, exclude: set[int] = frozenset()) -> list[int]:
    pool = [user_id for user_id in entrants if user_id not in exclude]
    return secrets.SystemRandom().sample(pool, min(count, len(pool)))


def mentions(user_ids: list[int]) -> str:
    return ", ".join(f"<@{u}>" for u in user_ids)


# ------------------------------------------------------------------------ display


def giveaway_embed(g: dict[str, Any]) -> discord.Embed:
    status = g["status"]
    color = {"active": discord.Color.gold(), "ended": discord.Color.dark_grey()}.get(status, discord.Color.red())
    embed = discord.Embed(title=f"🎉 {g['prize']}", color=color)
    lines = []
    if g["description"]:
        lines += [g["description"], ""]
    if status == "active":
        lines.append("Click **🎉 Enter** below to join!")
        lines.append(f"**Ends:** <t:{g['ends_at']}:R> (<t:{g['ends_at']}:f>)")
    elif status == "ended":
        lines.append(f"**Ended:** <t:{g['ends_at']}:R>")
    else:
        lines.append("**This giveaway was cancelled.**")
    lines.append(f"**Hosted by:** <@{g['host_id']}>")
    lines.append(f"**Winners:** {g['winner_count']}")
    if g["required_role_id"]:
        lines.append(f"**Required role:** <@&{g['required_role_id']}>")
    embed.description = "\n".join(lines)[:4096]
    embed.add_field(name="Entries", value=str(g["entries"]))
    if status == "ended":
        embed.add_field(
            name="🏆 Winner" + ("s" if len(g["winner_ids"]) != 1 else ""),
            value=mentions(g["winner_ids"])[:1024] or "Nobody entered",
            inline=False,
        )
    if g["image_name"]:
        embed.set_image(url=f"attachment://{g['image_name']}")
    embed.set_footer(text=f"Giveaway #{g['id']}")
    return embed


def giveaway_view(g: dict[str, Any]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    if g["status"] == "active":
        view.add_item(GiveawayButton(g["id"]))
    else:
        label = "Giveaway ended" if g["status"] == "ended" else "Giveaway cancelled"
        view.add_item(discord.ui.Button(label=label, emoji="🎉", style=discord.ButtonStyle.secondary, disabled=True))
    return view


class GiveawayButton(discord.ui.DynamicItem[discord.ui.Button], template=r"giveaway:enter:(?P<gid>[0-9]+)"):
    def __init__(self, giveaway_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Enter", emoji="🎉", style=discord.ButtonStyle.primary, custom_id=f"giveaway:enter:{giveaway_id}"
            )
        )
        self.giveaway_id = giveaway_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match[str]
    ) -> GiveawayButton:
        return cls(int(match["gid"]))

    async def callback(self, interaction: discord.Interaction[ShopBot]) -> None:
        db = interaction.client.db
        g = db.get_giveaway(self.giveaway_id)
        if not g or g["status"] != "active" or g["ends_at"] <= time.time():
            return await interaction.response.send_message("⏰ This giveaway has ended.", ephemeral=True)
        role_id = g["required_role_id"]
        if role_id and not any(r.id == role_id for r in interaction.user.roles):
            return await interaction.response.send_message(
                f"🔒 You need the <@&{role_id}> role to enter this giveaway.", ephemeral=True
            )
        if db.add_entry(g["id"], interaction.user.id):
            mark_dirty(interaction.client, g["id"])
            await interaction.response.send_message(
                f"🎉 You're in the giveaway for **{g['prize']}**! Good luck. Winners are drawn <t:{g['ends_at']}:R>.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "✅ You're already entered.", view=LeaveView(g["id"]), ephemeral=True
            )


class LeaveView(discord.ui.View):
    def __init__(self, giveaway_id: int) -> None:
        super().__init__(timeout=120)
        self.giveaway_id = giveaway_id

    @discord.ui.button(label="Leave giveaway", style=discord.ButtonStyle.danger)
    async def leave(self, interaction: discord.Interaction[ShopBot], button: discord.ui.Button) -> None:
        db = interaction.client.db
        g = db.get_giveaway(self.giveaway_id)
        if not g or g["status"] != "active":
            return await interaction.response.edit_message(content="⏰ This giveaway has ended.", view=None)
        db.remove_entry(self.giveaway_id, interaction.user.id)
        mark_dirty(interaction.client, self.giveaway_id)
        await interaction.response.edit_message(content="👋 You left the giveaway.", view=None)


def mark_dirty(bot: ShopBot, giveaway_id: int) -> None:
    """Queue the giveaway's entry count for a refresh (batched to avoid rate limits)."""
    cog = bot.get_cog("Giveaways")
    if cog:
        cog.dirty.add(giveaway_id)


# ---------------------------------------------------------------------- commands


def giveaway_autocomplete(status: str):
    async def autocomplete(
        interaction: discord.Interaction[ShopBot], current: str
    ) -> list[app_commands.Choice[int]]:
        current = current.lower()
        return [
            app_commands.Choice(name=f"#{g['id']} · {g['prize']} · {g['entries']} entries"[:100], value=g["id"])
            for g in interaction.client.db.list_giveaways(interaction.guild_id, status)
            if current in g["prize"].lower() or current in str(g["id"])
        ][:25]

    return autocomplete


class Giveaways(commands.Cog):
    def __init__(self, bot: ShopBot) -> None:
        self.bot = bot
        self.dirty: set[int] = set()

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(GiveawayButton)
        self.ticker.start()

    async def cog_unload(self) -> None:
        self.ticker.cancel()

    giveaway = app_commands.Group(
        name="giveaway",
        description="Run giveaways",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    # ------------------------------------------------------------- background

    @tasks.loop(seconds=15)
    async def ticker(self) -> None:
        for g in self.bot.db.due_giveaways(int(time.time())):
            try:
                await self.end_giveaway(g)
            except Exception:
                log.exception("Failed to end giveaway %s", g["id"])
        dirty, self.dirty = self.dirty, set()
        for giveaway_id in dirty:
            g = self.bot.db.get_giveaway(giveaway_id)
            if g and g["status"] == "active":
                try:
                    await self.update_message(g)
                except Exception:
                    log.exception("Failed to refresh giveaway %s", giveaway_id)

    @ticker.before_loop
    async def before_ticker(self) -> None:
        await self.bot.wait_until_ready()

    # ---------------------------------------------------------------- helpers

    def _channel(self, g: dict[str, Any]) -> discord.abc.Messageable | None:
        channel = self.bot.get_channel(g["channel_id"])
        return channel if isinstance(channel, discord.abc.Messageable) else None

    async def update_message(self, g: dict[str, Any]) -> None:
        channel = self._channel(g)
        if channel is None or not g["message_id"]:
            return
        try:
            await channel.get_partial_message(g["message_id"]).edit(embed=giveaway_embed(g), view=giveaway_view(g))
        except discord.NotFound:
            pass
        except discord.HTTPException:
            log.warning("Couldn't update giveaway message %s", g["message_id"], exc_info=True)

    async def announce(self, g: dict[str, Any], text: str) -> None:
        channel = self._channel(g)
        if channel is None:
            return
        reference = (
            discord.MessageReference(message_id=g["message_id"], channel_id=g["channel_id"], fail_if_not_exists=False)
            if g["message_id"]
            else None
        )
        try:
            await channel.send(text, reference=reference, allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            log.warning("Couldn't announce giveaway %s", g["id"], exc_info=True)

    async def end_giveaway(self, g: dict[str, Any]) -> list[int] | None:
        """Draw winners and announce them. None if it was already ended."""
        db = self.bot.db
        winners = draw_winners(db.entrant_ids(g["id"]), g["winner_count"])
        if not db.finish_giveaway(g["id"], "ended", winners):
            return None
        g = db.get_giveaway(g["id"])
        await self.update_message(g)
        if winners:
            await self.announce(
                g,
                f"🎉 Congratulations {mentions(winners)}! You won **{g['prize']}**! "
                "Contact staff to claim your prize.",
            )
        else:
            await self.announce(g, f"😢 Nobody entered the giveaway for **{g['prize']}**, so there's no winner.")
        return winners

    def _get(self, interaction: discord.Interaction, giveaway_id: int) -> dict[str, Any] | None:
        g = self.bot.db.get_giveaway(giveaway_id)
        return g if g and g["guild_id"] == interaction.guild_id else None

    # --------------------------------------------------------------- commands

    @giveaway.command(name="start", description="Start a giveaway with an Enter button.")
    @app_commands.describe(
        prize="What people can win, e.g. 'Meta pvp kit'",
        duration="How long it runs, e.g. 30m, 2h, 1d, 1d12h",
        winners="How many winners to draw (default 1)",
        channel="Where to post it (defaults to this channel)",
        description="Extra text shown in the giveaway. Use \\n for new lines.",
        required_role="Only people with this role can enter",
        ping="Role to ping when the giveaway starts (e.g. @Giveaways or @everyone)",
        image="A picture of the prize",
    )
    async def start(
        self,
        interaction: discord.Interaction[ShopBot],
        prize: app_commands.Range[str, 1, 200],
        duration: str,
        winners: app_commands.Range[int, 1, 50] = 1,
        channel: discord.TextChannel | None = None,
        description: app_commands.Range[str, 1, 2000] | None = None,
        required_role: discord.Role | None = None,
        ping: discord.Role | None = None,
        image: discord.Attachment | None = None,
    ) -> None:
        try:
            seconds = parse_duration(duration)
        except ValueError as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        image_name = None
        if image:
            ext = Path(image.filename).suffix.lower()
            if ext not in IMAGE_EXTENSIONS or image.size > 10 * 1024 * 1024:
                return await interaction.response.send_message(
                    "❌ The image must be a PNG, JPG, GIF or WEBP of 10 MB or less.", ephemeral=True
                )
            image_name = f"giveaway{ext}"
        if required_role and required_role.is_default():
            required_role = None

        await interaction.response.defer(ephemeral=True, thinking=True)
        target = channel or interaction.channel
        db = self.bot.db
        giveaway_id = db.create_giveaway(
            interaction.guild_id,
            target.id,
            interaction.user.id,
            prize.strip(),
            (description or "").replace("\\n", "\n").strip(),
            winners,
            int(time.time()) + seconds,
            required_role.id if required_role else None,
            image_name,
        )
        g = db.get_giveaway(giveaway_id)

        kwargs: dict[str, Any] = {"embed": giveaway_embed(g), "view": giveaway_view(g)}
        if image:
            kwargs["file"] = discord.File(io.BytesIO(await image.read()), filename=image_name)
        if ping:
            kwargs["content"] = "@everyone" if ping.is_default() else ping.mention
            kwargs["allowed_mentions"] = discord.AllowedMentions(everyone=True, roles=True)
        try:
            message = await target.send(**kwargs)
        except discord.HTTPException:
            db.delete_giveaway(giveaway_id)
            return await interaction.followup.send(
                f"❌ I couldn't post in {target.mention}. Check that I can send messages and embeds there.",
                ephemeral=True,
            )
        db.set_giveaway_message(giveaway_id, message.id)
        await interaction.followup.send(
            f"✅ Giveaway **#{giveaway_id}** started in {target.mention}. Winners are drawn <t:{g['ends_at']}:R>. "
            f"[Jump to it]({message.jump_url})",
            ephemeral=True,
        )

    @giveaway.command(name="end", description="End a giveaway now and draw the winners.")
    @app_commands.autocomplete(giveaway=giveaway_autocomplete("active"))
    async def end(self, interaction: discord.Interaction[ShopBot], giveaway: int) -> None:
        g = self._get(interaction, giveaway)
        if not g or g["status"] != "active":
            return await interaction.response.send_message("❌ That giveaway isn't running.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        winners = await self.end_giveaway(g)
        if winners is None:
            return await interaction.followup.send("That giveaway already ended.", ephemeral=True)
        result = f"Winners: {mentions(winners)}" if winners else "Nobody had entered, so there's no winner."
        await interaction.followup.send(f"✅ Ended giveaway **#{g['id']}**. {result}", ephemeral=True)

    @giveaway.command(name="reroll", description="Draw new winner(s) for an ended giveaway.")
    @app_commands.autocomplete(giveaway=giveaway_autocomplete("ended"))
    @app_commands.describe(winners="How many new winners to draw (default 1)")
    async def reroll(
        self, interaction: discord.Interaction[ShopBot], giveaway: int, winners: app_commands.Range[int, 1, 50] = 1
    ) -> None:
        g = self._get(interaction, giveaway)
        if not g or g["status"] != "ended":
            return await interaction.response.send_message(
                "❌ You can only reroll a giveaway that has ended.", ephemeral=True
            )
        db = self.bot.db
        new = draw_winners(db.entrant_ids(g["id"]), winners, exclude=set(g["winner_ids"]))
        if not new:
            return await interaction.response.send_message(
                "❌ There's nobody left to pick. Everyone who entered has already won.", ephemeral=True
            )
        db.add_winners(g["id"], new)
        g = db.get_giveaway(g["id"])
        await interaction.response.send_message(f"🔁 Rerolled! New winner(s): {mentions(new)}", ephemeral=True)
        await self.update_message(g)
        await self.announce(g, f"🔁 New winner: {mentions(new)}! You won **{g['prize']}**! Contact staff to claim it.")

    @giveaway.command(name="cancel", description="Cancel a running giveaway without picking a winner.")
    @app_commands.autocomplete(giveaway=giveaway_autocomplete("active"))
    async def cancel(self, interaction: discord.Interaction[ShopBot], giveaway: int) -> None:
        g = self._get(interaction, giveaway)
        if not g or not self.bot.db.finish_giveaway(g["id"], "cancelled", []):
            return await interaction.response.send_message("❌ That giveaway isn't running.", ephemeral=True)
        await interaction.response.send_message(f"🛑 Cancelled giveaway **#{g['id']}**.", ephemeral=True)
        await self.update_message(self.bot.db.get_giveaway(g["id"]))

    @giveaway.command(name="list", description="Show running giveaways.")
    async def list_giveaways(self, interaction: discord.Interaction[ShopBot]) -> None:
        active = self.bot.db.list_giveaways(interaction.guild_id, "active")
        if not active:
            return await interaction.response.send_message(
                "No giveaways running. Start one with `/giveaway start`.", ephemeral=True
            )
        lines = []
        for g in active:
            link = (
                f"https://discord.com/channels/{g['guild_id']}/{g['channel_id']}/{g['message_id']}"
                if g["message_id"]
                else f"<#{g['channel_id']}>"
            )
            lines.append(
                f"**#{g['id']}** [{g['prize']}]({link}) · {g['entries']} entries · "
                f"{g['winner_count']} winner(s) · ends <t:{g['ends_at']}:R>"
            )
        embed = discord.Embed(title="🎉 Running giveaways", description="\n".join(lines)[:4000], color=discord.Color.gold())
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: ShopBot) -> None:
    await bot.add_cog(Giveaways(bot))
