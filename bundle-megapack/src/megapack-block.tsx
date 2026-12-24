// Monthly bundle page: one Shop Builder custom block, no sidebar.
// Header and footer are Shop Builder's own blocks. Everything between them is here.
// Content comes from editions/<month>.json. build.py replaces the two placeholders below.
import { useEffect, useRef, useState } from "react";

type Game = { id: string; title: string; value: number; text: string; anchor?: boolean; trailer?: string };
type Price = { now: string; usd: number | null } | null;

const EDITION: any = __EDITION__;
const ASSETS: Record<string, string> = __ASSETS__;

const GAMES: Game[] = EDITION.games;
const HERO_MAX = 24;
const usd = (n: number) => "$" + n.toFixed(2);
const count = GAMES.length + (GAMES.length === 1 ? " game" : " games");
// The review page fills this in. On Shop Builder it stays empty.
const PREVIEW: any = {};
const TOTAL = GAMES.reduce((sum, g) => sum + g.value, 0);
const cover = (g: Game) => ASSETS[g.id + "-cover"];
const cart = (g: Game) => ASSETS[g.id + "-cart"];

function track(name: string) {
  try {
    const w = window as any;
    if (typeof w.clarity === "function") w.clarity("event", name);
  } catch (e) {
    /* analytics must never break the page */
  }
}

// The catalog is the only source of the selling price. The sample price shows only in sample editions.
function useOffer() {
  const { projectId, sku } = EDITION.bundle;
  const connected = Boolean(projectId && sku);
  const [price, setPrice] = useState<Price>(!connected && EDITION.sample ? { now: usd(EDITION.samplePrice), usd: EDITION.samplePrice } : null);
  const [status, setStatus] = useState<string>(connected ? "loading" : EDITION.sample ? "ready" : "unavailable");
  useEffect(() => {
    if (!connected) return;
    let gone = false;
    let timer: any;
    let abort: AbortController | null = null;
    const load = async (attempt: number) => {
      abort = new AbortController();
      const limit = setTimeout(() => abort && abort.abort(), 10000);
      try {
        const r = await fetch(
          `https://store.xsolla.com/api/v2/project/${projectId}/items/bundle/sku/${encodeURIComponent(sku)}`,
          { signal: abort.signal },
        );
        if (!r.ok) throw new Error(String(r.status));
        const p = (await r.json()).price;
        const amount = Number(p && p.amount);
        if (!(Number.isFinite(amount) && amount > 0)) throw new Error("no price");
        const money = new Intl.NumberFormat(undefined, { style: "currency", currency: p.currency });
        if (gone) return;
        setPrice({ now: money.format(amount), usd: p.currency === "USD" ? amount : null });
        setStatus("ready");
      } catch (e) {
        if (gone) return;
        // Two quick retries, then one a minute, so one bad request does not close the sale.
        if (attempt >= 2) setStatus("unavailable");
        timer = setTimeout(() => load(attempt + 1), attempt < 2 ? 2000 * (attempt + 1) : 60000);
      } finally {
        clearTimeout(limit);
      }
    };
    load(0);
    return () => {
      gone = true;
      clearTimeout(timer);
      if (abort) abort.abort();
    };
  }, []);
  const href = connected
    ? `https://purchase.xsolla.com/pages/buy?type=bundle&project_id=${projectId}&sku=${encodeURIComponent(sku)}` +
      (EDITION.bundle.testMode ? "&mode=sandbox" : "")
    : "";
  return { price, status, href };
}

function timeLeft(ms: number) {
  const hours = Math.floor(ms / 36e5);
  if (hours >= 48) return `${Math.floor(hours / 24)} days left`;
  if (hours >= 1) return `${hours} ${hours === 1 ? "hour" : "hours"} left`;
  return "Less than an hour left";
}

// Dates show in the buyer's own time zone.
const day = (ms: number) => new Date(ms).toLocaleDateString("en-US", { month: "long", day: "numeric" });
const moment = (ms: number) =>
  new Date(ms).toLocaleString("en-US", { month: "long", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });

export default function MonthlyBundlePage() {
  const resale = PREVIEW.resale ?? EDITION.resale;
  const backpack = EDITION.delivery === "backpack";
  const offer = useOffer();
  const [now, setNow] = useState(() => Date.now());
  const [open, setOpen] = useState<number | null>(null);
  const [pastBuy, setPastBuy] = useState(false);
  const [atEnd, setAtEnd] = useState(false);
  const heroBuy = useRef<HTMLDivElement>(null);
  const pageEnd = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!heroBuy.current || !pageEnd.current || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver((seen) =>
      seen.forEach((e) => {
        const above = !e.isIntersecting && e.boundingClientRect.top < 0;
        if (e.target === heroBuy.current) setPastBuy(above);
        else setAtEnd(e.isIntersecting || above);
      }),
    );
    io.observe(heroBuy.current);
    io.observe(pageEnd.current);
    return () => io.disconnect();
  }, []);
  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (open !== null && !d.open) d.showModal();
    if (open === null && d.open) d.close();
  }, [open]);

  const at = PREVIEW.now ?? now;
  const start = Date.parse(EDITION.startsAt);
  const end = Date.parse(EDITION.endsAt);
  const phase = at < start ? "soon" : at >= end ? "ended" : "live";
  const canBuy = phase === "live" && offer.status === "ready" && Boolean(offer.href || PREVIEW.on);
  // The sticky bar leaves before the footer, so it never covers it.
  const bar = pastBuy && !atEnd && open === null;
  // Compared only in dollars: the regular prices are U.S. prices.
  const compare = !offer.price || offer.price.usd !== null;
  const off = offer.price && offer.price.usd ? Math.floor((1 - offer.price.usd / TOTAL) * 100) : 0;

  const show = (i: number, from: string) => {
    setOpen(i);
    track("game_window_open");
    track("game_window_open_" + from);
  };

  const label =
    phase === "ended"
      ? "This edition has ended"
      : phase === "soon"
        ? "On sale " + day(start)
        : offer.status === "loading"
          ? "Loading price"
          : offer.status === "unavailable"
            ? "Not available right now"
            : !canBuy
              ? "Checkout is not connected"
              : "Buy now " + (offer.price ? offer.price.now : "");

  // A plain function, not a component: a component defined here would remount and drop keyboard focus.
  const buy = (from: string) =>
    canBuy && offer.href ? (
      <a className="mgp-buy" href={offer.href} onClick={() => track("buy_now_click")} data-from={from}>
        {label}
      </a>
    ) : (
      <button className="mgp-buy" type="button" disabled={!canBuy} onClick={() => track("buy_now_click")} data-from={from}>
        {label}
      </button>
    );

  const heroGames = GAMES.slice(0, HERO_MAX);
  // Even, centred rows, so no game is cropped or left alone on a last row.
  const n = heroGames.length;
  const rowCount = Math.max(1, Math.round(Math.sqrt(n / 1.6)));
  const sizes = Array.from({ length: rowCount }, () => Math.floor(n / rowCount));
  for (let left = n % rowCount, i = rowCount > 1 ? 1 : 0; left > 0; left--, i = i + 2 < rowCount ? i + 2 : 0) sizes[i]++;
  const even = sizes.every((v) => v === sizes[0]) && rowCount > 1;
  const cols = Math.max(4, ...sizes) + (even ? 0.5 : 0);
  let from = 0;
  const rows: Game[][] = sizes.map((v) => heroGames.slice(from, (from += v)));

  const anchors = GAMES.filter((g) => g.anchor);
  const rest = GAMES.filter((g) => !g.anchor);
  const fill = (c: number) => c - (rest.length % c);
  const game = open === null ? null : GAMES[open];

  const steps = backpack
    ? [
        ["Buy the pack", `One checkout covers ${GAMES.length === 1 ? "the game" : "all " + count}.`],
        ["Find your keys in Backpack", "Sign in with your Xsolla ID. Every key is there, sealed."],
        ["Open the ones you want", `Opening a key reveals the code. Activate it on ${EDITION.platform}.`],
        resale
          ? ["Pass on the rest", "Send a sealed key to a friend or sell it on the Xsolla marketplace."]
          : ["Save the rest", "Sealed keys wait in your Backpack until you want them."],
      ]
    : [
        ["Buy the pack", `One checkout covers ${GAMES.length === 1 ? "the game" : "all " + count}.`],
        ["Check your email", "Your keys arrive at the address you used to pay."],
        [`Activate on ${EDITION.platform}`, "Redeem each key in your account. The email shows how."],
        ["Play", "Every game is yours to keep."],
      ];

  const faq: [string, any][] = [
    [
      "When do I get my keys?",
      backpack
        ? "After your payment goes through. Sign in with the Xsolla ID you bought with and open your Backpack."
        : "After your payment goes through. We send them to the email address you used at checkout.",
    ],
    ["Where do the games activate?", `Every key in this edition activates on ${EDITION.platform}.`],
  ];
  if (backpack)
    faq.push([
      "What is a sealed key?",
      "A key you have not opened yet. The code stays hidden until you open it." +
        (resale ? " Once you open a key, it can no longer be sent or sold." : ""),
    ]);
  if (backpack && resale)
    faq.push([
      "Are resold keys official?",
      "Yes. Each key comes from the game's publisher and is tracked in Backpack. The publisher earns a commission on every resale.",
    ]);
  faq.push([
    "Can I get a refund?",
    <>
      The pack is sold as a set. Refunds follow the <a href={EDITION.links.refunds}>Xsolla Refund Policy</a>. For help
      with an order, contact <a href={EDITION.links.support}>Xsolla support</a>.
    </>,
  ]);

  return (
    <div className="mgp">
      <style>{CSS}</style>

      {(EDITION.sample || EDITION.bundle.testMode) && !PREVIEW.on && (
        <p className="mgp-draft">Draft edition. The lineup, price and dates are not final, and nothing here is for sale.</p>
      )}

      <section className="mgp-hero">
        <div className="mgp-pitch">
          <p className="mgp-edition">{EDITION.edition} edition</p>
          <h1>{EDITION.name}</h1>
          <p className="mgp-lead">
            {count}. One price.{backpack ? " Every key in your Backpack." : ""}
          </p>
          <p className="mgp-price">
            {offer.price && <strong>{offer.price.now}</strong>}
            {compare && <s>{usd(TOTAL)}</s>}
            {off > 0 && <span>{off}% off</span>}
          </p>
          <div ref={heroBuy}>
            {buy("hero")}
          </div>
          <p className="mgp-until">
            {phase === "live"
              ? `On sale until ${moment(end - 6e4)}. ${timeLeft(end - at)}.`
              : phase === "soon"
                ? `Opens ${moment(start)}.`
                : `Sales closed ${moment(end - 6e4)}.`}
          </p>
          <p className="mgp-fine">
            {usd(TOTAL)} is the combined U.S. {EDITION.platform} regular price, checked {EDITION.priceCheckedOn}.
          </p>
        </div>
        <div className="mgp-wall" style={{ ["--c" as any]: cols }}>
          {rows.map((row, r) => (
            <div className={"mgp-row" + (even ? (r % 2 ? " mgp-r" : " mgp-l") : "")} key={r} style={{ zIndex: r + 1 }}>
              {row.map((g) => (
                <button key={g.id} type="button" aria-label={"See " + g.title} onClick={() => show(GAMES.indexOf(g), "cartridge")}>
                  <img src={cart(g)} alt="" width="300" height="594" />
                </button>
              ))}
            </div>
          ))}
        </div>
      </section>

      <section className="mgp-band">
        <h2>
          {GAMES.length === 1 ? "The game" : `All ${GAMES.length} games`} in this pack
        </h2>
        <div className="mgp-anchors">
          {anchors.map((g) => (
            <button className="mgp-card mgp-big" type="button" key={g.id} onClick={() => show(GAMES.indexOf(g), "card")}>
              <img src={cover(g)} alt="" width="800" height="450" loading="lazy" />
              <b>{g.title}</b>
              <span>{g.text}</span>
              <em>
                Included <s>{usd(g.value)}</s>
              </em>
            </button>
          ))}
        </div>
        <div
          className="mgp-grid"
          style={{ ["--s4" as any]: fill(4), ["--s3" as any]: fill(3), ["--s2" as any]: fill(2) }}
        >
          {rest.map((g) => (
            <button className="mgp-card" type="button" key={g.id} onClick={() => show(GAMES.indexOf(g), "card")}>
              <img src={cover(g)} alt="" width="800" height="450" loading="lazy" />
              <b>{g.title}</b>
              <em>
                Included <s>{usd(g.value)}</s>
              </em>
            </button>
          ))}
          <div className="mgp-sum">
            {compare && (
              <p>
                Bought one by one
                <s>{usd(TOTAL)}</s>
              </p>
            )}
            {offer.price && (
              <p>
                In the pack
                <strong>{offer.price.now}</strong>
              </p>
            )}
            {buy("grid")}
          </div>
        </div>
      </section>

      <section className="mgp-how">
        <div>
          <h2>{backpack ? "How your Backpack works" : "How it works"}</h2>
          <ol>
            {steps.map(([t, d]) => (
              <li key={t}>
                <b>{t}</b>
                {d}
              </li>
            ))}
          </ol>
        </div>
      </section>

      {EDITION.charity && (
        <section className="mgp-band mgp-charity">
          <h2>{EDITION.charity.title}</h2>
          <p>{EDITION.charity.text}</p>
          <a href={EDITION.charity.url}>Learn more about {EDITION.charity.name}</a>
        </section>
      )}

      <section className="mgp-band mgp-faq">
        <h2>Questions</h2>
        <div>
          {faq.map(([q, a]) => (
            <details key={q}>
              <summary>{q}</summary>
              <p>{a}</p>
            </details>
          ))}
        </div>
      </section>

      <div ref={pageEnd} />
      <div className={"mgp-bar" + (bar ? " mgp-on" : "")}>
        <p>
          <b>{EDITION.name}</b>
          <span>{count}, {EDITION.edition}</span>
        </p>
        {buy("bar")}
      </div>

      <dialog
        ref={dialog}
        className="mgp-dialog"
        aria-label={game ? game.title : "Game"}
        onClose={() => setOpen(null)}
        onClick={(e) => e.target === dialog.current && setOpen(null)}
      >
        {game && open !== null && (
          <div>
            <img src={cover(game)} alt="" width="800" height="450" />
            <button className="mgp-x" type="button" onClick={() => setOpen(null)} aria-label="Close">
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                <path d="M2 2l12 12M14 2L2 14" stroke="currentColor" strokeWidth="2" />
              </svg>
            </button>
            <div className="mgp-info">
              <h3>{game.title}</h3>
              <p>{game.text}</p>
              {game.trailer && <a href={game.trailer}>Watch the trailer</a>}
              <p className="mgp-part">
                {usd(game.value)} on {EDITION.platform}. Included in the pack{GAMES.length > 1 ? ` with ${GAMES.length - 1} more` : ""}.
              </p>
              {buy("window")}
              {GAMES.length > 1 && (
                <div className="mgp-nav">
                  <button type="button" onClick={() => setOpen((open + GAMES.length - 1) % GAMES.length)}>
                    Previous game
                  </button>
                  <button type="button" onClick={() => setOpen((open + 1) % GAMES.length)}>
                    Next game
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </dialog>
    </div>
  );
}

const CSS = `
.mgp{--bg:#141d1f;--panel:#1c282b;--teal:#30474d;--neon:#73e8ff;--ink:#fff;--soft:#b9c6c9;--red:#ff8a7a;
 --display:"Pilat Wide","Krona One","Arial Black",sans-serif;--body:"Aktiv Grotesk",Inter,system-ui,sans-serif;
 --g:max(16px,4vw);background:var(--bg);color:var(--ink);font:16px/1.5 var(--body);overflow-x:clip}
.mgp *{box-sizing:border-box;min-width:0}
.mgp h1,.mgp h2,.mgp h3,.mgp p,.mgp ol{margin:0;padding:0}
.mgp h1,.mgp h2,.mgp h3{font-family:var(--display);font-weight:700;line-height:1.1;text-wrap:balance;color:var(--ink)}
.mgp h2{font-size:clamp(22px,2.6vw,34px)}
.mgp img{display:block;max-width:100%;height:auto}
.mgp a{color:var(--neon)}
.mgp button{font:inherit;color:inherit;cursor:pointer}
.mgp :focus-visible{outline:3px solid var(--neon);outline-offset:3px}
.mgp .mgp-sum :focus-visible{outline-color:#0c1416}
.mgp :is(a,button,summary){scroll-margin-bottom:96px}
.mgp :is(h1,h2,h3,b){overflow-wrap:anywhere}
.mgp-draft{background:#fff;color:#0c1416;padding:8px var(--g)!important;font-size:14px}
.mgp s{color:var(--soft)}
.mgp .mgp-buy{display:inline-flex;align-items:center;justify-content:center;min-height:56px;padding:0 32px;border:0;border-radius:4px;
 background:var(--neon);color:#0c1416;font:600 18px/1.2 var(--body);text-decoration:none;text-align:center;transition:background .15s}
.mgp .mgp-buy:hover{background:#b4f3ff}
.mgp .mgp-buy:disabled{background:var(--teal);color:var(--soft);cursor:not-allowed}
.mgp-hero{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:32px;align-items:center;background:var(--teal);
 padding:40px max(var(--g),calc((100% - 1320px)/2 + var(--g)));overflow:clip}
.mgp-pitch{display:grid;gap:14px;justify-items:start}
.mgp-edition{color:var(--neon);font-weight:600}
.mgp h1{font-size:clamp(30px,4vw,56px);line-height:1.04}
.mgp-lead{font-size:clamp(17px,1.5vw,21px)}
.mgp-price{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 14px}
.mgp-price strong{font:700 clamp(30px,3.2vw,44px)/1 var(--display)}
.mgp-price s{font-size:20px;color:#d3dcde}
.mgp-price span{background:var(--bg);color:var(--neon);padding:3px 10px;border-radius:4px;font-weight:600}
.mgp-until{font-weight:500}
.mgp-fine{font-size:13px;color:#d3dcde;max-width:46ch}
.mgp-wall{--w:calc(100%/var(--c))}
.mgp-row{display:flex;justify-content:center;position:relative}
.mgp-row+.mgp-row{margin-top:-16%}
.mgp-l{justify-content:flex-start}.mgp-r{justify-content:flex-end}
.mgp-row button{flex:0 0 var(--w);background:none;border:0;padding:0 1% 0 0;transition:transform .2s}
.mgp-row button:hover,.mgp-row button:focus-visible{transform:translateY(-14px)}
.mgp-row img{width:100%}
.mgp-band{max-width:1320px;margin:0 auto;padding:clamp(40px,6vw,80px) var(--g)}
.mgp-anchors{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:4px;margin-top:24px}
.mgp-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px;margin-top:4px}
.mgp .mgp-card{display:flex;flex-direction:column;gap:6px;background:var(--panel);border:0;padding:0 0 16px;text-align:left;overflow:hidden;transition:background .15s}
.mgp-card img{width:100%;aspect-ratio:16/9;object-fit:cover}
.mgp .mgp-card:hover{background:var(--teal)}
.mgp-card>:not(img){padding:0 16px}
.mgp-card b{padding-top:8px!important;font-weight:600;font-size:17px;line-height:1.3}
.mgp-card span{color:var(--soft)}
.mgp-card em{font-style:normal;color:var(--neon);margin-top:auto}
.mgp-big b{font:700 clamp(18px,1.8vw,24px)/1.2 var(--display);padding-top:14px!important}
.mgp-sum{grid-column:span var(--s4);background:var(--neon);color:#0c1416;padding:20px;display:flex;flex-direction:column;justify-content:center;gap:12px}
.mgp-sum p{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:0 12px}
.mgp-sum s{color:inherit}
.mgp-sum strong{font:700 24px/1.1 var(--display)}
.mgp .mgp-sum .mgp-buy{background:#0c1416;color:#fff;padding:0 16px}
.mgp .mgp-sum .mgp-buy:hover{background:#30474d}
.mgp .mgp-sum .mgp-buy:disabled{background:#30474d;color:#d3dcde}
.mgp-how{background:var(--teal)}
.mgp-how>div{max-width:1320px;margin:0 auto;padding:clamp(40px,5vw,64px) var(--g)}
.mgp-how ol{list-style:none;counter-reset:s;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:28px;margin-top:28px}
.mgp-how li{counter-increment:s;color:#dfe7e9}
.mgp-how li::before{content:counter(s);display:block;font:700 40px/1 var(--display);color:var(--neon);margin-bottom:12px}
.mgp-how b{display:block;color:#fff;font-size:18px;margin-bottom:4px}
.mgp-charity p{max-width:65ch;margin:16px 0}
.mgp-faq{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:24px}
.mgp-faq details{border-top:1px solid var(--teal)}
.mgp-faq summary{padding:18px 0;font-weight:600;font-size:18px;cursor:pointer}
.mgp-faq details p{padding:0 0 20px;color:var(--soft);max-width:65ch}
.mgp-bar{position:fixed;inset:auto 0 0;z-index:50;display:flex;align-items:center;justify-content:space-between;gap:16px;background:#0c1416;
 border-top:1px solid var(--teal);padding:10px var(--g) calc(10px + env(safe-area-inset-bottom,0px));transform:translateY(100%);visibility:hidden;transition:transform .2s,visibility .2s}
.mgp-on,.mgp-bar:focus-within{transform:none;visibility:visible}
.mgp-bar p{display:grid}.mgp-bar span{color:var(--soft);font-size:14px}
.mgp-dialog{border:0;padding:0;background:var(--panel);color:var(--ink);width:min(720px,calc(100vw - 24px));max-height:calc(100dvh - 24px);border-radius:4px;overflow:auto}
.mgp-dialog::backdrop{background:rgba(6,10,11,.82)}
.mgp-dialog>div{position:relative}
.mgp-dialog img{width:100%;aspect-ratio:16/9;object-fit:cover}
.mgp .mgp-x{position:absolute;top:12px;right:12px;width:44px;height:44px;border:0;border-radius:4px;background:#0c1416;display:grid;place-items:center}
.mgp-info{padding:24px;display:grid;gap:12px}
.mgp-info h3{font-size:clamp(20px,3vw,28px)}
.mgp .mgp-part{color:var(--neon)}
.mgp-nav{display:flex;justify-content:space-between}
.mgp .mgp-nav button{background:none;border:0;min-height:44px;padding:0;text-decoration:underline;text-underline-offset:4px}
@media(max-width:1000px){.mgp-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.mgp-sum{grid-column:span var(--s3)}}
@media(max-width:760px){
 .mgp-hero{grid-template-columns:minmax(0,1fr);padding:20px 16px 28px;gap:24px}
 .mgp-pitch{gap:9px}
 .mgp-pitch>div{width:100%}.mgp-pitch .mgp-buy{width:100%}
 .mgp-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.mgp-sum{grid-column:span var(--s2);padding:14px}
 .mgp-sum strong{font-size:18px}
 .mgp-card>:not(img){padding-inline:12px}
 .mgp-faq{grid-template-columns:minmax(0,1fr)}
 .mgp-bar .mgp-buy{min-height:48px;padding:0 18px;font-size:16px}
 .mgp-bar span{display:none}
}
@media(prefers-reduced-motion:reduce){.mgp *{transition:none!important}}
`;
