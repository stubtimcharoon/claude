# Backpack Megapack page

A one-page monthly bundle for Shop Builder, with no sidebar. One JSON file per month, one custom block, one script.

| File | What it is |
| --- | --- |
| `editions/2027-01.json` | The month's content: games, dates, SKU, switches |
| `assets/<game id>-cover.webp`, `-cart.webp` | Art, 800x450 and 300 px wide |
| `src/megapack-block.tsx` | The page. It stays the same from month to month |
| `build.py` | Checks an edition and builds the review page |
| `push.py` | Puts it on an unpublished Shop Builder site |

## Put it on Shop Builder

Needs Xsolla CLI 1.10 or later, a test project and a browser sign-in on the same computer.

    xsolla auth login
    xsolla config set merchant-id <id>
    xsolla config set project-id <id>
    xsolla config set sandbox false
    python3 push.py editions/2027-01.json --slug <slug>
    python3 push.py editions/2027-01.json --slug <slug> --yes --preview

Without `--yes` it only shows the plan. It never publishes. With sandbox off, every `xsolla` command reaches the live
project, so use a test project.

## A new month

1. Copy the last edition's JSON. Change the games, dates and SKU.
2. Add two images per game.
3. Run `python3 build.py editions/<month>.json`, serve `dist/preview` and look at it.
4. Run `push.py`.
5. Before launch, `python3 build.py editions/<month>.json --launch` lists what is not ready for buyers.

## Switches

- `delivery`: `backpack` or `email`. It changes the steps and the questions.
- `resale`: shows the send and sell copy. Keep it `false` until the marketplace takes game keys.
- `charity`: `null`, or `{ "name", "title", "text", "url" }`.
- `sample`: allows a typed price. Otherwise the price comes from the catalog.

## Not proven yet

- The block has not run on Shop Builder. `push.py` was tested only against a stand-in CLI.
- The buy link does not pass the buyer's Xsolla ID, so keys would go out by email. Backpack delivery needs sign-in
  before checkout. `--launch` blocks on this.
- It is one large block, while the AI Kit advises one block per section. That keeps a month in one file, but texts
  can't be edited or translated in the Shop Builder editor.
- Pilat Wide and Aktiv Grotesk must be set up on the site. Without them the page uses fallback fonts.
