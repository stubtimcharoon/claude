# Backpack Megapack page

A one-page monthly bundle for Shop Builder, with no sidebar. One JSON file per month, one custom block, one script.

| File | What it is |
| --- | --- |
| `editions/2027-01.json` | The month's content: games, dates, SKU, switches |
| `editions/template.json` | A blank month to copy |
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
    python3 push.py editions/2027-01.json --slug <slug> --use-site
    python3 push.py editions/2027-01.json --slug <slug> --use-site --yes

First make an empty site in Publisher Account, under Shop Builder, and use its address as `<slug>`. A site created by the
CLI has no common layout, so it does not open in the editor. `--use-site` adds one page at `/bundle` and leaves the other
pages alone. Close the editor tab before each push, because an open tab overwrites it.

Without `--yes` it only shows the plan. It never publishes. With sandbox off, every `xsolla` command reaches the live
project, so use a test project. It records its page in `.site.json`, so keep that file and push from one computer. If a run stops partway, run the same command again.

## A new month

1. Copy `editions/template.json` to `editions/<month>.json` and fill it in. Dates look like `2027-02-26T00:00:00Z`.
   Set `anchor` to `true` on the two or three biggest games: they get the large cards. The layout fits any number of games.
2. Add two images per game to `assets/`, named after the game's `id`: `<id>-cover.webp` and `<id>-cart.webp`.
3. Run `python3 build.py editions/<month>.json`, serve `dist/preview` and look at it.
4. Run `push.py`.
5. Before launch, `python3 build.py editions/<month>.json --launch` lists what is not ready for buyers.

## Switches

- `delivery`: `backpack` or `email`. It changes the steps and the questions.
- `resale`: shows the send and sell copy. Keep it `false` until the marketplace takes game keys.
- `charity`: `null`, or `{ "name", "title", "text", "url" }`.
- `sample`: allows a typed price, marks the page as a draft and turns the button off. Otherwise the price comes from the
  catalog.
- `startsAt`, `endsAt`: end them with `Z` (UTC). The page shows them in each buyer's own time zone.

## Not proven yet

- The block has not run on Shop Builder. `push.py` was tested only against a stand-in CLI.
- `delivery: "backpack"` is not ready for buyers, and `--launch` blocks on it.
- Until then, `delivery: "email"` is the version that can sell.
- It is one large block, while the AI Kit advises one block per section. That keeps a month in one file, but texts
  can't be edited or translated in the Shop Builder editor.
- Pilat Wide and Aktiv Grotesk must be set up on the site. Without them the page uses fallback fonts.
