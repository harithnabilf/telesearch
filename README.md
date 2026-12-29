# TeleSearch

Search your own Telegram groups for Malaysian property posts and compare them in one table.

![TeleSearch showing 14 listings in Seksyen 7 Shah Alam, with one row open to show the original post](docs/images/telesearch.png)

The picture shows the demo. All names, numbers and listings in it are made up.

## What it does

Property agents post in Telegram groups in many different styles. TeleSearch finds the posts for a place, and Google Gemini reads each one and fills in a row: price, type, location, bedrooms, size, tenure and contact.

- Knows common spellings. "Sek 7", "Section 7" and "Seksyen 7" are the same, and so are "Tmn Sri Muda" and "Taman Seri Muda". "Seksyen 17" is another place.
- Also finds words from the post, such as "terrace Seksyen 7" or a university nearby.
- Shows saved listings at once, then adds new ones while it reads Telegram. You can stop it at any time.
- Filters by sale or rent, price, bedrooms and property type. Sorts by any main column.
- Opens the original post or a WhatsApp chat from each row.
- Lets you star a listing or mark it as unavailable. Both are saved.
- Reads each post only once. A post is read again only if its text changes.
- Shows cards instead of a table in a narrow window, and follows your light or dark setting.

<img src="docs/images/telesearch-mobile.png" width="280" alt="The same listings as cards in a narrow window">

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It also downloads Python if you do not have it.

```bash
git clone https://github.com/harithnabilf/telesearch.git
cd telesearch
uv run telesearch
```

Your browser opens at `http://127.0.0.1:8000`. Press Ctrl+C in the terminal to stop. The command is the same on Windows, macOS and Linux.

Without uv, you need Python 3.12 or newer. Run `pip install .` in the folder, then `telesearch`.

## Try the demo

```bash
uv run telesearch --demo
```

The demo uses made-up listings and a pretend Telegram and Gemini. It needs no accounts, and it forgets everything when you stop it.

## First-run setup

The first time, the browser shows a setup page. You need:

1. A Telegram **API ID** and **API hash**. Sign in at [my.telegram.org](https://my.telegram.org/apps), open "API development tools" and create an app.
2. The **phone number** of your Telegram account, with its country code.
3. A **Gemini API key** from [Google AI Studio](https://aistudio.google.com/apikey).

Telegram then sends you a login code. Type it on the page, and your two-step password if your account has one. You only do this once. To change something later, choose "Accounts" at the top of the page.

## Options and settings

| Option | What it does |
| --- | --- |
| `--port 8001` | Use another port. The default is 8000. |
| `--no-browser` | Do not open the browser. |
| `--demo` | Use made-up listings. |
| `--version` | Show the version. |

You do not need any environment variables. If you set one, it wins over the value from the setup page.

| Variable | Default | What it is |
| --- | --- | --- |
| `TELESEARCH_HOME` | `~/.telesearch` | Folder for settings, the Telegram session and the database |
| `TELEGRAM_API_ID` | from setup | Telegram API ID |
| `TELEGRAM_API_HASH` | from setup | Telegram API hash |
| `TELEGRAM_PHONE_NUMBER` | from setup | Phone number with country code |
| `TELEGRAM_MAX_POSTS` | `1000` | Most posts to take from Telegram in one search |
| `TELEGRAM_SEARCH_ALIASES` | see `locations.py` | Other spellings, such as `seksyen:sek,sec;jalan:jln`. Replaces the default list |
| `AI_API_KEY` | from setup | Gemini API key |
| `AI_MODEL` | `gemini-3.5-flash-lite` | Gemini model |
| `AI_RPM` | `10` | Most Gemini requests per minute. Set it to the limit of your key |

## How a search works

1. The page shows the listings that are already saved for the place.
2. TeleSearch searches Telegram for each common spelling of the place.
3. It drops reposts, clear "want to buy" ads, lists of links and posts about other places.
4. It skips posts it has read before, including posts that were not a listing.
5. It sends the rest to Gemini, 8 posts in one request. If an answer is missing or broken, it asks once more for those posts only. When the limit per minute is reached, the page shows how long it waits.
6. It cleans up each answer and saves it at once. "RM 455k" becomes 455000, and 012-000 0001 becomes 60120000001. New rows appear on the page.

One post can offer homes in several places. All of them are saved, but the table shows only those in the place you searched for. The summary counts the others.

If something goes wrong, the page says what happened. For example, it tells you how long Telegram wants you to wait, or that the daily limit of your Gemini key is used up. What was read so far stays saved.

Gemini can make mistakes. Open the original post before you decide anything.

## Privacy

- **Sent to Google:** the text of the posts that step 5 sends, with any names and phone numbers written in them. Group names and Telegram accounts are not sent. On the free tier, Google may use what you send to improve its products.
- **Sent to Telegram:** your login and the places you search for.
- **Stays on your computer:** your settings, the Telegram session and the saved listings, in `~/.telesearch`. The files are not encrypted, so do not share this folder. Anyone who has the session file can use your Telegram account.
- Your two-step password goes to Telegram and is never saved. The page never shows your saved keys.
- Private chats are ignored. Only groups and channels are used.
- Only your own computer can open the page. Other websites cannot use it through your browser.

To remove everything, delete the `~/.telesearch` folder. Then open Telegram, go to Settings, Devices, and end the session.

## Project structure

```text
src/telesearch/
  cli.py             the telesearch command
  web.py             the web app, its pages and security checks
  listing_routes.py  API for searching and for saved listings
  setup_routes.py    API for the setup page
  backend.py         holds the settings, database, accounts and current search
  config.py          reads and saves settings
  search.py          one search from start to end
  telegram.py        signs in to Telegram and searches it
  gemini.py          asks Gemini to read posts
  listing.py         one listing, and cleaning of messy values
  posts.py           reposts and posts that are not worth reading
  locations.py       compares place names
  db.py, store.py    database tables, saving, filtering and sorting
  demo.py            demo mode, with its posts in demo_posts.json
  static/            the pages: plain HTML, CSS and JavaScript
tests/               tests with a pretend Telegram and Gemini
```

It is built with FastAPI, Telethon, the Google Gen AI SDK, SQLAlchemy and SQLite.

## Tests

```bash
uv run pytest
```

The tests need no accounts and no internet.
