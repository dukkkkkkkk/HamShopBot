"""Commands for server admins: configuring the shop and managing products."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from .. import embeds, posting, ui
from ..money import format_price, parse_price

if TYPE_CHECKING:
    from ..bot import ShopBot

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024


async def product_autocomplete(
    interaction: discord.Interaction[ShopBot], current: str
) -> list[app_commands.Choice[int]]:
    db = interaction.client.db
    currency = db.currency(interaction.guild_id)
    current = current.lower()
    return [
        app_commands.Choice(
            name=f"{p['name']} ({format_price(p['price_cents'], currency)})"[:100], value=p["id"]
        )
        for p in db.list_products(interaction.guild_id)
        if current in p["name"].lower()
    ][:25]


def clean_text(text: str) -> str:
    # Slash command inputs can't contain line breaks, so let admins type \n.
    return text.replace("\\n", "\n").strip()


class Admin(commands.Cog):
    def __init__(self, bot: ShopBot) -> None:
        self.bot = bot

    product = app_commands.Group(
        name="product",
        description="Manage shop products",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    # ----------------------------------------------------------------- helpers

    def _get(self, interaction: discord.Interaction, product_id: int) -> dict[str, Any] | None:
        product = self.bot.db.get_product(product_id)
        if product and product["guild_id"] == interaction.guild_id:
            return product
        return None

    async def _save_image(self, product_id: int, attachment: discord.Attachment) -> str:
        ext = Path(attachment.filename).suffix.lower()
        if ext not in IMAGE_EXTENSIONS:
            raise ValueError("Image must be a PNG, JPG, GIF or WEBP file.")
        if attachment.size > MAX_IMAGE_BYTES:
            raise ValueError("Image must be 10 MB or smaller.")
        folder = self.bot.data_dir / "images"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob(f"{product_id}.*"):
            old.unlink()
        path = folder / f"{product_id}{ext}"
        await attachment.save(path)
        return str(path)

    # ------------------------------------------------------------------ config

    @app_commands.command(name="shopconfig", description="Configure the shop (run with no options to view).")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        staff_role="Role that can see order tickets and mark them completed",
        ping_role="Role to ping when an order is placed (defaults to the staff role)",
        ticket_category="Category where order ticket channels are created",
        log_channel="Channel where new orders and updates are logged",
        currency="Currency symbol shown before prices, e.g. $ or €",
        payment_info="Shown in every order ticket, e.g. 'PayPal: you@example.com'. Use \\n for new lines.",
        min_order="Minimum order total, e.g. 5.00 (0 = no minimum)",
        min_items="Minimum number of items per order (0 = no minimum)",
        clear="Turn off / unset one setting",
    )
    @app_commands.choices(
        clear=[
            app_commands.Choice(name=label, value=key)
            for key, label in {
                "staff_role_id": "Staff role",
                "ping_role_id": "Order ping role",
                "ticket_category_id": "Ticket category",
                "log_channel_id": "Log channel",
                "payment_info": "Payment info",
                "min_order_cents": "Minimum order total",
                "min_order_items": "Minimum items",
            }.items()
        ]
    )
    async def shopconfig(
        self,
        interaction: discord.Interaction[ShopBot],
        staff_role: discord.Role | None = None,
        ping_role: discord.Role | None = None,
        ticket_category: discord.CategoryChannel | None = None,
        log_channel: discord.TextChannel | None = None,
        currency: app_commands.Range[str, 1, 5] | None = None,
        payment_info: app_commands.Range[str, 1, 1000] | None = None,
        min_order: str | None = None,
        min_items: app_commands.Range[int, 0, 100_000] | None = None,
        clear: app_commands.Choice[str] | None = None,
    ) -> None:
        db = self.bot.db
        updates: dict[str, Any] = {}
        warnings: list[str] = []
        if staff_role:
            updates["staff_role_id"] = staff_role.id
        if ping_role:
            if ping_role.is_default():
                return await interaction.response.send_message(
                    "❌ Pick a real role, not @everyone.", ephemeral=True
                )
            updates["ping_role_id"] = ping_role.id
            me = interaction.guild.me
            if not ping_role.mentionable and not me.guild_permissions.mention_everyone:
                warnings.append(
                    f"⚠️ I can't ping {ping_role.mention} yet. Either turn on **Allow anyone to @mention "
                    "this role** in the role's settings, or give me the **Mention @everyone, @here and "
                    "All Roles** permission."
                )
        if ticket_category:
            updates["ticket_category_id"] = ticket_category.id
        if log_channel:
            updates["log_channel_id"] = log_channel.id
        if currency:
            updates["currency"] = currency.strip()
        if payment_info:
            updates["payment_info"] = clean_text(payment_info)
        if min_order is not None:
            try:
                updates["min_order_cents"] = parse_price(min_order)
            except ValueError as e:
                return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        if min_items is not None:
            updates["min_order_items"] = min_items
        if clear:
            updates[clear.value] = 0 if clear.value.startswith("min_") else None
        if updates:
            db.update_settings(interaction.guild_id, **updates)

        s = db.get_settings(interaction.guild_id)
        cur = s["currency"]

        def role(key: str, fallback: str = "Not set") -> str:
            return f"<@&{s[key]}>" if s[key] else fallback

        embed = discord.Embed(title="⚙️ Shop settings", color=discord.Color.blurple())
        embed.add_field(name="Staff role", value=role("staff_role_id"))
        embed.add_field(name="Order ping role", value=role("ping_role_id", "Staff role"))
        embed.add_field(
            name="Ticket category", value=f"<#{s['ticket_category_id']}>" if s["ticket_category_id"] else "Not set"
        )
        embed.add_field(name="Log channel", value=f"<#{s['log_channel_id']}>" if s["log_channel_id"] else "Not set")
        embed.add_field(name="Currency", value=cur)
        embed.add_field(
            name="Minimum order",
            value=" and ".join(
                part
                for part in (
                    format_price(s["min_order_cents"], cur) if s["min_order_cents"] else "",
                    f"{s['min_order_items']} items" if s["min_order_items"] else "",
                )
                if part
            )
            or "None",
        )
        embed.add_field(name="Payment info", value=s["payment_info"] or "Not set", inline=False)
        content = "\n".join((["✅ Settings saved."] if updates else []) + warnings) or None
        await interaction.response.send_message(content, embed=embed, ephemeral=True)

    # ---------------------------------------------------------------- products

    @product.command(name="add", description="Create a new product.")
    @app_commands.describe(
        name="Product name, e.g. 'Meta pvp kit'",
        price="Price, e.g. 1.49",
        description="Short description. Use \\n for new lines.",
        image="Upload a picture of the product",
        image_url="...or link to an image instead",
        stock="How many are available (leave empty for unlimited)",
    )
    async def product_add(
        self,
        interaction: discord.Interaction[ShopBot],
        name: app_commands.Range[str, 1, 256],
        price: str,
        description: app_commands.Range[str, 0, 4000] = "",
        image: discord.Attachment | None = None,
        image_url: str | None = None,
        stock: app_commands.Range[int, 0, 1_000_000] | None = None,
    ) -> None:
        try:
            price_cents = parse_price(price)
        except ValueError as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        if image_url and not image_url.startswith(("http://", "https://")):
            return await interaction.response.send_message("❌ image_url must start with https://", ephemeral=True)

        await interaction.response.defer(ephemeral=True, thinking=True)
        db = self.bot.db
        product_id = db.add_product(
            interaction.guild_id, name.strip(), clean_text(description), price_cents, image_url, stock
        )
        if image:
            try:
                db.update_product(product_id, image_path=await self._save_image(product_id, image))
            except (ValueError, discord.HTTPException) as e:
                db.delete_product(product_id)
                return await interaction.followup.send(f"❌ {e}", ephemeral=True)

        product = db.get_product(product_id)
        file = embeds.product_file(product)
        await interaction.followup.send(
            f"✅ Created product **#{product_id}**. Preview below. "
            "Use `/product post` to put it in a channel.",
            embed=embeds.product_embed(product, db.currency(interaction.guild_id)),
            **({"file": file} if file else {}),
            ephemeral=True,
        )

    @product.command(name="edit", description="Change a product. Posted cards update automatically.")
    @app_commands.autocomplete(product=product_autocomplete)
    @app_commands.describe(
        product="Product to edit",
        name="New name",
        price="New price, e.g. 1.49",
        description="New description. Use \\n for new lines.",
        image="Upload a new picture",
        image_url="...or link to a new image",
        stock="New stock amount",
        unlimited_stock="Set to True to remove the stock limit",
    )
    async def product_edit(
        self,
        interaction: discord.Interaction[ShopBot],
        product: int,
        name: app_commands.Range[str, 1, 256] | None = None,
        price: str | None = None,
        description: app_commands.Range[str, 0, 4000] | None = None,
        image: discord.Attachment | None = None,
        image_url: str | None = None,
        stock: app_commands.Range[int, 0, 1_000_000] | None = None,
        unlimited_stock: bool = False,
    ) -> None:
        current = self._get(interaction, product)
        if not current:
            return await interaction.response.send_message("❌ Product not found.", ephemeral=True)

        updates: dict[str, Any] = {}
        if name:
            updates["name"] = name.strip()
        if description is not None:
            updates["description"] = clean_text(description)
        if price is not None:
            try:
                updates["price_cents"] = parse_price(price)
            except ValueError as e:
                return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        if unlimited_stock:
            updates["stock"] = None
        elif stock is not None:
            updates["stock"] = stock
        if image_url:
            if not image_url.startswith(("http://", "https://")):
                return await interaction.response.send_message(
                    "❌ image_url must start with https://", ephemeral=True
                )
            updates["image_url"] = image_url
            updates["image_path"] = None

        await interaction.response.defer(ephemeral=True, thinking=True)
        db = self.bot.db
        if image:
            try:
                updates["image_path"] = await self._save_image(product, image)
            except (ValueError, discord.HTTPException) as e:
                return await interaction.followup.send(f"❌ {e}", ephemeral=True)
        elif "image_path" in updates and current["image_path"]:
            Path(current["image_path"]).unlink(missing_ok=True)

        if not updates:
            return await interaction.followup.send("Nothing to change.", ephemeral=True)

        db.update_product(product, **updates)
        updated = db.get_product(product)
        await posting.refresh_posts(self.bot, updated, image_changed="image_path" in updates)
        file = embeds.product_file(updated)
        await interaction.followup.send(
            "✅ Product updated.",
            embed=embeds.product_embed(updated, db.currency(interaction.guild_id)),
            **({"file": file} if file else {}),
            ephemeral=True,
        )

    @product.command(name="delete", description="Delete a product and its posted cards.")
    @app_commands.autocomplete(product=product_autocomplete)
    async def product_delete(self, interaction: discord.Interaction[ShopBot], product: int) -> None:
        current = self._get(interaction, product)
        if not current:
            return await interaction.response.send_message("❌ Product not found.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await posting.delete_posts(self.bot, product)
        self.bot.db.delete_product(product)
        if current["image_path"]:
            Path(current["image_path"]).unlink(missing_ok=True)
        await interaction.followup.send(f"🗑️ Deleted **{current['name']}**.", ephemeral=True)

    @product.command(name="list", description="List all products.")
    async def product_list(self, interaction: discord.Interaction[ShopBot]) -> None:
        db = self.bot.db
        products = db.list_products(interaction.guild_id)
        if not products:
            return await interaction.response.send_message(
                "No products yet. Create one with `/product add`.", ephemeral=True
            )
        currency = db.currency(interaction.guild_id)
        lines = []
        for p in products:
            stock = "∞" if p["stock"] is None else str(p["stock"])
            lines.append(f"`#{p['id']}` **{p['name']}** — {format_price(p['price_cents'], currency)} · stock {stock}")
        embed = discord.Embed(title="📦 Products", description="\n".join(lines)[:4000], color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @product.command(name="post", description="Post product cards with cart buttons in a channel.")
    @app_commands.autocomplete(product=product_autocomplete)
    @app_commands.describe(
        product="Product to post (leave empty to post every product plus a View cart button)",
        channel="Where to post (defaults to this channel)",
    )
    async def product_post(
        self,
        interaction: discord.Interaction[ShopBot],
        product: int | None = None,
        channel: discord.TextChannel | None = None,
    ) -> None:
        target = channel or interaction.channel
        if product is not None:
            found = self._get(interaction, product)
            if not found:
                return await interaction.response.send_message("❌ Product not found.", ephemeral=True)
            products = [found]
        else:
            products = self.bot.db.list_products(interaction.guild_id)
            if not products:
                return await interaction.response.send_message(
                    "No products yet. Create one with `/product add`.", ephemeral=True
                )

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            for p in products:
                await posting.post_product(self.bot, target, p)
            if product is None:
                await target.send(
                    embed=discord.Embed(
                        title="🛒 Ready to order?",
                        description="Add items with the buttons above, then view your cart to check out.",
                        color=discord.Color.blurple(),
                    ),
                    view=ui.cart_panel_view(),
                )
        except discord.Forbidden:
            return await interaction.followup.send(
                f"❌ I don't have permission to send messages in {target.mention}.", ephemeral=True
            )
        await interaction.followup.send(f"✅ Posted {len(products)} product(s) in {target.mention}.", ephemeral=True)


async def setup(bot: ShopBot) -> None:
    await bot.add_cog(Admin(bot))
