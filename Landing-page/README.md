# Kolligent — Landing Page

The production marketing site for **Kolligent**. A self-contained, **static HTML/CSS**
page — no framework, no build step. Deployed by Vercel straight from this folder.

> This replaced the previous Angular 20 landing app. It's now a single `index.html`
> plus `styles.css`, which keeps the page fast, dependency-free, and trivial to deploy.

## Run it locally

```bash
# from this folder
python3 -m http.server 4202
# then open http://localhost:4202
```

Use the **language dropdown** in the nav (🇮🇱 עברית / 🇺🇸 English / 🇸🇦 العربية) to switch
the whole page, including RTL direction. The choice persists in `localStorage`.

## Files

| File          | Purpose                                                                |
| ------------- | ---------------------------------------------------------------------- |
| `index.html`  | Page markup + inline JS (mobile menu, scroll reveal, language switcher, sign-up modal) |
| `styles.css`  | The full "light editorial" design system as CSS tokens + components     |
| `favicon.svg` | The Kolligent mark                                                      |
| `vercel.json` | Static deploy config (`framework: null`, no build, serves this folder)  |
| `tests/k6/`   | k6 smoke + load tests run by `.github/workflows/landing-page-ci.yml`    |

## Internationalization (he / en / ar)

Default language is **Hebrew**. Every translatable element carries `data-he` / `data-ar`
attributes; the original markup text is the English. A small inline script in
`index.html`:

- captures the English on load, swaps `innerHTML` (and form placeholders via
  `data-he-ph` / `data-ar-ph`) per language,
- sets `<html lang>` / `<html dir>` (RTL for he + ar) before first paint to avoid a
  layout flash,
- persists the selection to `localStorage['kolligent_lang']` (same key the old Angular
  app used).

Fonts: `Inter` (Latin/UI/wordmark), `Noto Sans Hebrew`, `Noto Sans Arabic` — selected
per `[lang]`. The Latin wordmark in the inline logo sprite is pinned to `direction: ltr`
so it never clips under RTL.

## Design system

### Type (brand stack — no serif)
- `Inter` (Latin, numerals, wordmark, UI) — weights 300–900, from Google Fonts.
- `Noto Sans Hebrew` / `Noto Sans Arabic` for RTL copy.
- Editorial restraint via **weight contrast** (display 800/900, eyebrows 300/400 +
  uppercase tracking). Under RTL, eyebrows drop the uppercase + tracking.

### Color tokens (`:root` in `styles.css`)
- Surfaces: `--canvas #F5F6FD`, `--canvas-deep #ECEEFB`, frosted glass.
- Accent: `--grad linear-gradient(135deg,#605DFF,#7A45EF,#9135E8)`, `--primary #605DFF`,
  `--spark #9135E8`, `--success #17A44F`.
- Text: `--ink #16183A`, `--text-2 #4B4F70`, `--muted #7B80A0`.

### Page rhythm
1. **Hero** — display headline + indigo bloom + the AI call-summary glass mock.
2. **Marquee** — value-prop ticker (translated, RTL-aware).
3. **Key features** — 3-up glass cards.
4. **"No lead left behind"** — glass band.
5. **How it works** (5 steps).
6. **Who it's for** — Agencies / Real estate / Any sales team.
7. **Real-estate market briefing** — the extra edge for real estate.
8. **Trust strip** — Hebrew-AI / cloud / live-in-a-day / no-commitment.
9. **FAQ** — accordion.
10. **Final CTA**.
11. **Footer** — 5-column.

## Sign-up

Every "Start for free" / "Contact sales" trigger opens the **sign-up modal** (`#signup`)
instead of redirecting. **Submit sends for real via EmailJS** (`service_kolligent` /
`template_4z9pszu` / public key `xpxVt0mNHBM9yL17J`, loaded from the EmailJS CDN), sending
`from_name`, `email` / `reply_to`, `phone`, `agents`, `business_type`, `comments`. A
WhatsApp fallback points at `wa.me/972509444706`. The recipient inbox is configured in the
EmailJS dashboard (template → "To Email"), not in this repo.

## Deploy

Vercel deploys this folder as a static site on push to `main` / `dev`
(`vercel.json` → `framework: null`, no build command, output = this directory). CI
(`.github/workflows/landing-page-ci.yml`) serves the static files and runs the k6
smoke + load tests as a quality gate.
