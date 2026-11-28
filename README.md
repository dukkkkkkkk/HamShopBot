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
3. **Install and run** (Python 3.10+):

   ```bash
   pip install -r requirements.txt
   cp .env.example .env        # then put your token in .env
   python -m shopbot
   ```

   Put your server ID in `DEV_GUILD_ID` so slash commands show up right away
   (right-click your server icon → *Copy Server ID*; needs Developer Mode turned on in Discord settings).

## Using it

### Admin commands (need *Manage Server*)

| Command | What it does |
| --- | --- |
| `/shopconfig` | Set the staff role, ticket category, log channel, currency symbol and payment instructions. Run with no options to see the current settings. |
| `/product add` | Create a product: name, price, description, image upload (or image URL), optional stock. |
| `/product edit` | Change any field. Cards already posted update automatically. |
| `/product delete` | Delete a product and its posted cards. |
| `/product list` | List products with IDs, prices and stock. |
| `/product post` | Post one product card, or leave `product` empty to post **all** products plus a **View cart** button. |

Slash command text can't contain line breaks, so type `\n` in descriptions and payment info to start a new line.

### Customer commands

| Command | What it does |
| --- | --- |
| `/cart` | View your cart, check out, or empty it. |

### Example

```
/shopconfig staff_role:@Staff ticket_category:Orders payment_info:PayPal: you@example.com\nSend a screenshot after paying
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
```
