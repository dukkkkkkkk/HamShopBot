# HamShopBot user guide

How to run your shop day to day: setting it up in Discord, adding products, taking orders and
using discount codes. To install the bot on a server first, see the [README](README.md).

**Contents**

1. [Set up your shop (10 minutes)](#1-set-up-your-shop-10-minutes)
2. [Products](#2-products)
3. [How customers order](#3-how-customers-order)
4. [Handling orders (staff)](#4-handling-orders-staff)
5. [Discount codes](#5-discount-codes)
6. [Giveaways](#6-giveaways)
7. [Settings reference](#7-settings-reference)
8. [Testing and resetting](#8-testing-and-resetting)
9. [Troubleshooting](#9-troubleshooting)
10. [Managing the bot on your VPS](#10-managing-the-bot-on-your-vps)

---

## 1. Set up your shop (10 minutes)

### Step 1: Prepare your Discord server

Create these first (Server Settings → Roles / Channels):

| What | Example | Why |
|---|---|---|
| A **staff role** | `@Staff` | People with it can see every order and mark it completed or cancelled. |
| A **category** for orders | `ORDERS` | Each new order gets its own private channel here. |
| A **shop channel** | `#shop` | Where your product cards go. Make it read-only for members (turn off *Send Messages* for @everyone) so it stays tidy. Customers can still click the buttons. |
| A **log channel** (optional) | `#order-log` | Staff-only. The bot posts every new, completed or cancelled order here. |
| A **ping role** (optional) | `@Sellers` | Gets pinged when a new order comes in. If you skip it, the staff role is pinged. |

### Step 2: Tell the bot about them

Type `/shopconfig` and fill in the options. You can set them all at once or one at a time:

```
/shopconfig staff_role:@Staff ticket_category:ORDERS log_channel:#order-log currency:$
```

Then add your payment instructions. These are shown in every order channel:

```
/shopconfig payment_info:PayPal (friends & family): you@example.com\nSend a screenshot of the payment here.
```

> **Tip:** Slash commands can't contain line breaks. Type `\n` wherever you want a new line.

Run `/shopconfig` with no options at any time to see your current settings.

### Step 3: Add a product and post it

```
/product add name:Meta pvp kit price:1.49 description:blast protection boots image:(upload a picture)
/product post channel:#shop
```

That's it, your shop is open. 🎉

> **Who can use admin commands?** By default, anyone with the **Manage Server** permission. To let
> other roles use them (or hide them), go to **Server Settings → Integrations → HamShopBot**.

---

## 2. Products

### Add a product: `/product add`

| Option | Required | Example | Notes |
|---|---|---|---|
| `name` | ✅ | `Meta pvp kit` | Up to 256 characters. |
| `price` | ✅ | `1.49` | `$1.49`, `1.49` and `1,000` all work. |
| `description` | | `blast protection boots` | Use `\n` for new lines. |
| `image` | | *(upload)* | PNG, JPG, GIF or WEBP, up to 10 MB. Shown big on the card. |
| `image_url` | | `https://…/kit.png` | Use instead of uploading, if the picture is online. |
| `stock` | | `50` | Leave empty for unlimited. |

You'll get a private preview of the card, which only you can see. Nothing is posted yet.

### Post products: `/product post`

- `/product post product:Meta pvp kit` posts **one** product.
- `/product post` with no product posts **every** product, then a **🛒 View cart** button underneath.
- Add `channel:#shop` to post somewhere other than the channel you're typing in.

Each card has four buttons:

| Button | What it does |
|---|---|
| ➕ **Add one** | Adds 1 to the customer's cart |
| ➖ **Remove one** | Takes 1 away |
| ➕ **Add multiple** | Opens a box to type an amount (up to 999) |
| 🗑️ **Remove all** | Removes that product from the cart completely |

### Edit a product: `/product edit`

Pick the product from the list, then fill in **only** what you want to change. Every card you've already
posted **updates automatically**, so you don't need to repost.

- Change the price: `/product edit product:Meta pvp kit price:1.99`
- Restock: `/product edit product:Meta pvp kit stock:100`
- Remove the stock limit: `/product edit product:Meta pvp kit unlimited_stock:True`
- New picture: `/product edit product:Meta pvp kit image:(upload)`

### Other product commands

| Command | What it does |
|---|---|
| `/product list` | Every product with its ID, price and stock |
| `/product delete` | Deletes the product, removes its posted cards and takes it out of everyone's cart |

### About stock

- If a product has stock, its card shows **"X left"** or **"Out of stock"**.
- Customers can't add more than what's left.
- Stock is **taken when someone checks out** and **given back if the order is cancelled**.

---

## 3. How customers order

You can share this section with your customers.

1. **Add items.** Use the buttons under any product in the shop channel. The bot replies privately
   (only you can see it) with your cart total.
2. **Open your cart.** Press **🛒 View cart**, or type `/cart`.
3. **Discount code (optional).** Press **🏷️ Discount code** and type it in. The cart shows the
   discount straight away.
4. **Check out.** Press **💳 Checkout**. A private order channel opens that only you and the staff can see.
5. **Pay.** Follow the payment instructions in that channel and send proof if asked.
6. **Wait for staff.** They'll deliver your order and mark it completed.

Other cart buttons: **✖️ Remove code** takes a discount code off, and **🗑️ Empty cart** clears everything.

> Your cart is saved, so you can come back later. To cancel an order after checking out, ask staff in your order channel.

---

## 4. Handling orders (staff)

When someone checks out:

1. A channel like **`#order-12-username`** appears in your orders category.
2. The bot pings the customer and the **ping role** (or the staff role if no ping role is set).
3. The order message shows the items, the discount code (if any), the total, and your payment instructions.
4. If you set a log channel, a copy goes there too.

Each order has three buttons. **Only staff can use them**, meaning the staff role or anyone with
Manage Server.

| Button | When to use it | What happens |
|---|---|---|
| ✅ **Mark completed** | You've been paid and delivered | Order turns green; logged |
| ❌ **Cancel order** | Customer didn't pay / changed their mind | Order turns red; **stock and discount code use are given back**; logged |
| 🔒 **Close ticket** | You're finished with the channel | The channel is **deleted** after 5 seconds |

> **Do it in this order:** mark the order **completed** or **cancelled** first, then **close** the ticket.
> Closing only deletes the channel; it doesn't change the order's status. The log channel keeps the record.

**Typical flow:** customer checks out → you check the payment → deliver the items in-game →
**Mark completed** → **Close ticket**.

---

## 5. Discount codes

### Create a code: `/discount create`

| Option | Required | Example | Notes |
|---|---|---|---|
| `code` | ✅ | `SUMMER10` | Letters, numbers, `-` and `_`. Not case-sensitive (`summer10` works too). |
| `type` | ✅ | `Percentage` or `Fixed amount` | |
| `amount` | ✅ | `10` | 10% off for Percentage, or $10.00 off for Fixed amount. |
| `max_uses` | | `50` | Total orders that can use it. Empty means unlimited. |
| `min_order` | | `5.00` | Code only works on orders of at least this much. |
| `expires_in_days` | | `7` | Stops working after this many days. |
| `once_per_customer` | | `True` | Each person can use it only once. |

**Examples**

```
/discount create code:WELCOME type:Percentage amount:15 once_per_customer:True
/discount create code:FLASH5 type:Fixed amount amount:5 min_order:20 max_uses:10 expires_in_days:2
```

### Manage codes

| Command | What it does |
|---|---|
| `/discount list` | All codes, how many times each was used, and when they expire |
| `/discount delete` | Removes a code (and takes it out of any carts it's in) |

### Good to know

- A fixed discount never makes an order go below $0.
- If an order is **cancelled**, that use of the code is given back.
- If a code expires or runs out while it's sitting in someone's cart, they're told at checkout and the code is removed.

---

## 6. Giveaways

### Start one: `/giveaway start`

| Option | Required | Example | Notes |
|---|---|---|---|
| `prize` | ✅ | `Meta pvp kit` | What people can win. |
| `duration` | ✅ | `1d` | `30m`, `2h`, `1d`, `1d12h`, `1 week`… (1 minute to 60 days) |
| `winners` | | `3` | How many winners to draw. Default 1. |
| `channel` | | `#giveaways` | Where to post it. Defaults to the channel you're in. |
| `description` | | `Ends Friday!` | Extra text. Use `\n` for new lines. |
| `required_role` | | `@Member` | Only people with this role can enter. |
| `ping` | | `@Giveaways` | Pings this role (or `@everyone`) when it starts. |
| `image` | | *(upload)* | A picture of the prize. |

```
/giveaway start prize:Meta pvp kit duration:1d winners:2 channel:#giveaways ping:@Giveaways image:(upload)
```

### What happens

1. The bot posts the giveaway with an **🎉 Enter** button and a live countdown.
2. People click **Enter** to join. Clicking again lets them **leave**. The entry count on the post updates every few seconds.
3. When time runs out, the bot **draws random winners automatically**, pings them in the channel, and marks the post as ended.
4. Winners are told to contact staff to claim the prize. You hand it over yourself, for example with a 100%-off discount code.

Giveaways keep running if the bot restarts. One that was due to end while the bot was offline ends as soon as it's back.

### Managing giveaways

| Command | What it does |
|---|---|
| `/giveaway list` | Running giveaways, with entries, end times and links |
| `/giveaway end` | End one **now** and draw the winners |
| `/giveaway reroll` | Draw new winner(s) for an ended giveaway, e.g. if a winner doesn't respond. Never picks someone who already won it. |
| `/giveaway cancel` | Stop one without picking a winner |

> **Tip:** to give a winner their prize through the shop, make a one-use code
> (`/discount create code:WINNER123 type:Percentage amount:100 max_uses:1`) and send it to them.

---

## 7. Settings reference

Everything is set with `/shopconfig`. Run it with no options to see your current settings.

| Option | What it does | Default |
|---|---|---|
| `staff_role` | Who can see all orders and use the order buttons | Only people with Manage Server |
| `ping_role` | Pinged on every new order, and can see order channels | Pings the staff role |
| `ticket_category` | Where order channels are created | Not in any category |
| `log_channel` | Where orders are logged | No log |
| `currency` | Symbol shown before prices (`$`, `€`, `£`…) | `$` |
| `payment_info` | Payment instructions shown in each order | None |
| `min_order` | Smallest order total allowed (before discounts) | No minimum |
| `min_items` | Smallest number of items per order | No minimum |
| `clear` | Turns one of the settings above off | |

Examples:

```
/shopconfig min_order:3.00
/shopconfig clear:Order ping role
```

> **Ping not working?** Discord only lets the bot ping a role if the role has *"Allow anyone to
> @mention this role"* turned on, or the bot has the *"Mention @everyone, @here and All Roles"* permission.
> `/shopconfig` warns you if neither is true.

---

## 8. Testing and resetting

To try the whole flow yourself:

1. Add a product, post it, add it to your cart and check out.
2. Press the buttons in the order channel.

When you're done testing, run:

```
/orders reset
```

- It **deletes every order** and the next one is **#1** again.
- It asks you to confirm before doing anything.
- It also deletes the old order channels. Use `delete_ticket_channels:False` to keep them.
- Stock and discount code uses held by unfinished orders are given back.

> ⚠️ Only use this before you open the shop. It erases your order history.

---

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| Slash commands don't show up | Wait up to an hour after the first start, or set `DEV_GUILD_ID` so they appear instantly (see README). Restarting Discord (Ctrl+R) also helps. |
| "I couldn't create your order channel" | Give the bot **Manage Channels**, and make sure it can see the orders category. |
| Order channels fail only when a category is set | The bot needs to see that category and have **Manage Channels** in it. Open the category's permissions and give the bot's role *View Channel* and *Manage Channels*. |
| The role ping doesn't notify anyone | See the ping tip in [Settings reference](#7-settings-reference). |
| Buttons say "This interaction failed" | The bot is offline. Check it with `hamshop status` / `hamshop logs`. |
| "Only staff can do that" | Give that person the staff role set in `/shopconfig`. |
| A product card shows no picture | The image link stopped working. Upload the picture instead with `/product edit … image:`. |
| Wrong price on old cards | Use `/product edit`; posted cards update automatically. If a card was deleted by hand, post it again. |

---

## 10. Managing the bot on your VPS

If you installed with the one-command installer, SSH into your server and use:

| Command | What it does |
|---|---|
| `hamshop status` | Is the bot running? |
| `hamshop logs` | Live log (Ctrl+C to exit); the first place to look when something's wrong |
| `hamshop restart` | Restart the bot |
| `hamshop update` | Get the newest version (your products and orders are kept) |
| `hamshop backup` | Save products, orders and images to a file |
| `hamshop token` | Change the bot token |

Back up now and then with `hamshop backup`, especially before updating.
