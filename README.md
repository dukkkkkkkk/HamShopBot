# HamShopBot

A Discord shop bot. Post product cards with a picture, description and price, and customers
build a cart with buttons:

- **➕ Add one** / **➖ Remove one**
- **➕ Add multiple** (opens a box to type a number)
- **🗑️ Remove all**

Customers check out from their cart. The bot then opens a **private order channel**
that only they and your staff can see, with the order summary and your payment instructions.
Staff mark the order **completed** or **cancelled** (cancelling puts stock back) and close the ticket.

Buttons keep working after the bot restarts.

## Setup

1. **Create the bot.** Go to <https://discord.com/developers/applications> → *New Application* →
   *Bot* → *Reset Token* and copy the token.
2. **Invite it.** *OAuth2 → URL Generator*: tick the `bot` and `applications.commands` scopes, then these
   bot permissions: *Manage Channels, Manage Roles, View Channels, Send Messages, Embed Links,
   Attach Files, Read Message History*. Open the generated URL and add the bot to your server.
3. **Run it** using one of the options below.

### Option A: VPS with one command (recommended)

Works on any Ubuntu 22.04+ or Debian 12+ VPS (DigitalOcean, Hetzner, Vultr, OVH, Contabo, …).
SSH into the server and run:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/dukkkkkkkk/HamShopBot.git
cd HamShopBot
sudo ./deploy/install.sh
```

The installer asks for your bot token (and checks it with Discord), plus your server ID if you have one.
It then sets the bot up as a background service that **starts on boot and restarts itself if it
crashes**. When it says `bot is online!`, you're done.

Manage the bot with the `hamshop` command:

| Command | What it does |
| --- | --- |
| `hamshop logs` | Watch the bot's log live (Ctrl+C to exit) |
| `hamshop status` | Is it running? |
| `hamshop restart` | Restart the bot (also `start` / `stop`) |
| `hamshop update` | Download the latest code and restart. Your products and orders are kept. |
| `hamshop backup` | Save products, orders and images to a `.tar.gz` |
| `hamshop token` | Change the bot token |
| `hamshop uninstall` | Remove the bot (asks before deleting your data) |

Where things live: code in `/opt/hamshopbot`, token in `/opt/hamshopbot/.env`,
shop data in `/opt/hamshopbot/data`. The bot runs as its own locked-down `hamshop` user.

**Even easier: install while creating the server.** Most providers have a *Startup script*, *User data* or
*Cloud-init* box on the create page. Open [`deploy/startup-script.sh`](deploy/startup-script.sh), fill in
your token at the top, and paste the whole file into that box. The bot installs itself on first boot
(2–5 minutes). Follow along with `sudo tail -f /var/log/hamshopbot-install.log`. Providers keep a copy of
that text, so run `hamshop token` afterwards to switch to a fresh token.

> If your GitHub repo is private, `git clone` will ask you to log in. Use your GitHub username and a
> [personal access token](https://github.com/settings/tokens) as the password.

### Option B: Docker

If your server already has Docker:

```bash
git clone https://github.com/dukkkkkkkk/HamShopBot.git && cd HamShopBot
cp .env.example .env && nano .env          # paste your token
docker compose up -d --build
docker compose logs -f                     # watch the logs
```

To update, run `git pull && docker compose up -d --build`. Data is kept in the `shopdata` Docker volume.

### Option C: Run it on your own computer

Needs Python 3.10+:

```bash
pip install -r requirements.txt
cp .env.example .env        # then put your token in .env
python -m shopbot
```

**Tip:** set `DEV_GUILD_ID` to your server ID so slash commands show up straight away; otherwise they can
take up to an hour (right-click your server icon → *Copy Server ID*; needs Developer Mode turned on in Discord settings).

## Using it

📖 **New here? Read the [user guide](GUIDE.md)**: shop setup step by step, products, handling orders,
discount codes, giveaways and troubleshooting.

### Admin commands (need *Manage Server*)

| Command | What it does |
| --- | --- |
| `/shopconfig` | Set the staff role, the role to ping on new orders, ticket category, log channel, currency symbol, payment instructions and minimum order (total and/or number of items). Use `clear` to turn a setting off. Run with no options to see the current settings. |
| `/product add` | Create a product: name, price, description, image upload (or image URL), optional stock. |
| `/product edit` | Change any field. Cards already posted update automatically. |
| `/product delete` | Delete a product and its posted cards. |
| `/product list` | List products with IDs, prices and stock. |
| `/product post` | Post one product card, or leave `product` empty to post **all** products plus a **View cart** button. |
| `/discount create` | Make a discount code: % or fixed amount off, with optional max uses, minimum order, expiry in days and once-per-customer. |
| `/discount list` / `/discount delete` | See codes (with how often each was used) or remove one. |
| `/orders reset` | Delete **all** orders so numbering starts again at #1 (handy after testing). Asks you to confirm, gives back stock and code uses held by pending orders, and can delete the old ticket channels. |
| `/giveaway start` | Post a timed giveaway with an **Enter** button. Winners are drawn and pinged automatically. Also `/giveaway end`, `reroll`, `cancel` and `list`. |

Slash command text can't contain line breaks, so type `\n` in descriptions and payment info to start a new line.

### Customer commands

| Command | What it does |
| --- | --- |
| `/cart` | View your cart, enter a discount code, check out, or empty it. |

### Example

```
/shopconfig staff_role:@Staff ticket_category:Orders payment_info:PayPal: you@example.com\nSend a screenshot after paying
/shopconfig ping_role:@Sellers min_order:5.00
/discount create code:SUMMER10 type:Percentage amount:10 expires_in_days:30
/product add name:Meta pvp kit price:1.49 description:blast protection boots image:<upload>
/product post channel:#shop
```

## How it works

- Data lives in `data/shop.db` (SQLite) and uploaded product images in `data/images/`. Back up the `data/` folder.
- Prices are stored in cents, so there are no rounding errors.
- Stock is optional. When set, it's reserved at checkout and returned if the order is cancelled.
- Payment is handled by your staff in the order channel. The bot doesn't take payments itself.

## Project layout

```
shopbot/
  bot.py         bot startup, command sync
  db.py          SQLite storage (products, carts, orders, settings)
  ui.py          buttons, quantity box, checkout and order tickets
  embeds.py      product, cart and order embeds
  posting.py     posting and refreshing product cards, order log
  money.py       price parsing and formatting
  cogs/admin.py  /shopconfig and /product commands
  cogs/shop.py   /cart
  cogs/discounts.py  /discount commands
  cogs/orders.py     /orders reset
  cogs/giveaways.py  /giveaway commands and the automatic winner draw
deploy/
  install.sh     VPS installer (systemd service)
  hamshop        the `hamshop` management command
```
