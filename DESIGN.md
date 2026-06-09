# DESIGN.md — Kolligent Design System

The canonical design reference for all Kolligent surfaces: Landing-page, Frontend-voice
(app dashboard), video compositions, and marketing assets.

**Read this before any design work. Update it when tokens change in code.**

Sources of truth this file was compiled from:
- `Landing-page/styles.css` — full light-canvas token system
- `videos/call-to-insight/design.md` — dark canvas + motion rules
- `Landing-page/index.html` — logo, component patterns, RTL/i18n logic

---

## Brand Identity

| Field      | Value                                                              |
| ---------- | ------------------------------------------------------------------ |
| Product    | Kolligent                                                          |
| Tagline    | "From call to insight in 3 seconds"                               |
| Market     | Israeli sales teams & real-estate professionals                    |
| Languages  | Hebrew (default · RTL), Arabic (RTL), English (LTR)               |
| Mood       | Fast, smart, premium-tech. B2B-credible — not startup toy, not enterprise bloat. |
| Voice      | Confident Israeli business tool. Hebrew-first. Terse. No hype.    |

---

## Palette

### Light Canvas (Landing-page, marketing collateral)

| Role                | Token              | Value                                                              |
| ------------------- | ------------------ | ------------------------------------------------------------------ |
| Canvas base         | `--canvas`         | `#F5F6FD` — airy indigo-white; **never flat `#fff`**              |
| Canvas deep         | `--canvas-deep`    | `#ECEEFB` — footer / alternating section band                     |
| Glass fill          | `--glass`          | `rgba(255, 255, 255, 0.72)`                                        |
| Glass strong        | `--glass-strong`   | `rgba(255, 255, 255, 0.92)`                                        |
| Hairline            | `--hairline`       | `rgba(28, 33, 80, 0.10)`                                           |
| Hairline soft       | `--hairline-soft`  | `rgba(28, 33, 80, 0.06)`                                           |
| Hairline strong     | `--hairline-strong`| `rgba(28, 33, 80, 0.16)`                                           |
| **Brand gradient**  | `--grad`           | `linear-gradient(135deg, #605DFF, #7A45EF, #9135E8)`              |
| Brand gradient soft | `--grad-soft`      | `linear-gradient(135deg, rgba(96,93,255,.16), rgba(145,53,232,.12))` |
| Primary             | `--primary`        | `#605DFF`                                                          |
| Primary deep        | `--primary-deep`   | `#4936F5`                                                          |
| Spark / accent end  | `--spark`          | `#9135E8`                                                          |
| Success             | `--success`        | `#17A44F`                                                          |
| Ink / headings      | `--ink`            | `#16183A`                                                          |
| Body text           | `--text-2`         | `#4B4F70`                                                          |
| Muted / labels      | `--muted`          | `#7B80A0`                                                          |

### Dark Canvas (App dashboard, video compositions)

| Role                | Value                                                              |
| ------------------- | ------------------------------------------------------------------ |
| Canvas base         | `#0A0E19` — near-black, indigo-tinted; **never pure `#000`**      |
| Canvas deep         | `#070A12`                                                          |
| Card glass fill     | `rgba(22, 28, 46, 0.66)` — blurred over canvas                    |
| Card border         | `rgba(255, 255, 255, 0.10)`                                        |
| **Brand gradient**  | `linear-gradient(135deg, #605DFF, #7A45EF, #9135E8)`              |
| Primary solid       | `#605DFF`                                                          |
| Primary deep        | `#4936F5`                                                          |
| Text primary        | `#F3F5FF`                                                          |
| Text secondary      | `#B6BCD2`                                                          |
| Text muted          | `#8A90A8`                                                          |
| Success (brand)     | `#37D80A`; on dark for AA contrast: `#5BE886`                     |
| Flash / spark       | `#C8C5FF` — light end of the gradient                             |

**One accent hue only:** the indigo→purple gradient. Every neutral tints toward it.
No cyan. No neon. No warm tones. No second accent.

---

## Typography

| Role    | Font stack                                                        | When                              |
| ------- | ----------------------------------------------------------------- | --------------------------------- |
| `--sans` | `"Inter", "SF Pro Display", system-ui, helvetica, sans-serif`    | Latin, numerals, UI labels, wordmark |
| `--heb` | `"Noto Sans Hebrew", "Inter", system-ui, sans-serif`             | `[lang="he"]`, `[dir="rtl"]`     |
| `--ar`  | `"Noto Sans Arabic", "Inter", system-ui, sans-serif`             | `[lang="ar"]` (overrides `--heb`) |

**Weights:** 300 · 400 · 500 · 600 · 700 · 800 · 900

Rules:
- Extreme weight contrast in hero / motion: 300–400 for labels, 800–900 for headlines and timers.
- `font-variant-numeric: tabular-nums` on ALL numerals, counters, and timers.
- Load Inter + Noto Sans Hebrew + Noto Sans Arabic via Google Fonts CDN before first paint.
- Apply `document.fonts.ready` gate before any Pretext `prepare()` call.

**Wordmark (`Kolligent`):**
- Font: Inter 800, `letter-spacing: -0.9px`
- Fill: `#16183A` on light canvas · `#F3F5FF` on dark canvas
- Always LTR — force `direction: ltr; unicode-bidi: isolate` on any element carrying it (SVG `<text>`, `<span>`).

---

## Spacing Scale

| Token        | Value  |
| ------------ | ------ |
| `--s-hair`   | `1px`  |
| `--s-xxs`    | `4px`  |
| `--s-xs`     | `8px`  |
| `--s-sm`     | `12px` |
| `--s-md`     | `16px` |
| `--s-lg`     | `24px` |
| `--s-xl`     | `32px` |
| `--s-xxl`    | `48px` |
| `--s-section`| `56px` |

Section rhythm: `96px` vertical gap between major content blocks on desktop.

---

## Border Radius

| Token      | Value    | Use                                        |
| ---------- | -------- | ------------------------------------------ |
| `--r-xs`   | `4px`    | Badges, tiny chips                         |
| `--r-sm`   | `8px`    | Small elements                             |
| `--r-md`   | `12px`   | Inputs, dropdowns, tooltips                |
| `--r-lg`   | `16px`   | Medium cards                               |
| `--r-card` | `28px`   | Feature cards, summary cards, dialog boxes |
| `--r-pill` | `9999px` | CTAs, language tags, status pills          |

Video compositions scale up: use `28px` → card, `999px` → chips/pills, `18px` → inner rows.

---

## Layout

| Token      | Value    |
| ---------- | -------- |
| `--maxw`   | `1200px` |
| `--gutter` | `40px`   |

Breakpoints: `375px` (mobile) · `768px` (tablet) · `1024px` (laptop) · `1440px` (desktop)

---

## Depth & Shadow

**Light canvas:**
- Cards: `1px hairline` border + mild `box-shadow` tinted with `--primary` at 8–12% opacity.
- Sections: hairline dividers (`--hairline`), frosted-glass cards.

**Dark canvas:**
- Cards: faint inner highlight + indigo drop-glow. Never a flat `0 2px 4px #000`.
- Atmospheric orbs: large blurred radial gradients at `opacity < 0.15`. One orb per section max.
- Background grid: `1px` lines at `rgba(28, 33, 80, 0.06)`.

---

## Motion

| Transition              | Duration | Easing     | Notes                                |
| ----------------------- | -------- | ---------- | ------------------------------------ |
| Hero call → summary     | `~0.4s`  | Ease-in-out| Zoom-through + gradient flash ("whoosh") |
| Scene exit / outro      | `~0.5s`  | Ease-out   | Blur crossfade. Gentle.              |
| UI hover / focus        | `200ms`  | Ease-out   | State transitions                    |
| Decorative breathe      | Varied   | Varied     | Glow pulse, waveform, card float. Vary eases — no two independent tweens share one ease in a scene. |

Always respect `prefers-reduced-motion` — substitute opacity fade for motion.

---

## RTL / i18n

- **Default:** Hebrew (`lang="he"`, `dir="rtl"`).
- Switch font stack on `[lang="he"]` or `[dir="rtl"]` → `--heb`. On `[lang="ar"]` → `--ar` (placed after RTL rule; wins via specificity).
- Apply `lang` + `dir` attributes before first paint (inline script) — never let the page flash the wrong direction.
- Numbers stay LTR inside RTL copy (₪2,000, 4:12, 8) — let the Unicode Bidi Algorithm handle it.
- The `Kolligent` wordmark is always LTR regardless of page direction.
- Touch targets minimum `44px` — especially important for RTL inputs and icon buttons.

---

## Logo

SVG inline symbol — `viewBox="0 0 178 38"`:

```
Waveform path:  fill: none; stroke: url(#kg); stroke-width: 13; stroke-linecap: round
Arrow fill:     fill: url(#kg)
Gradient #kg:   135deg — #605DFF → #7A45EF → #9135E8
Wordmark text:  Inter 800, letter-spacing -0.9, fill #16183A (light) / #F3F5FF (dark)
                direction: ltr; unicode-bidi: isolate  ← always
```

---

## CTA Patterns

| Variant   | Style                                                             |
| --------- | ----------------------------------------------------------------- |
| Primary   | Gradient fill or `--primary` solid, `--r-pill`, Inter 600–700, white text |
| Ghost     | `1px --hairline` border, transparent fill, `--primary` text      |
| Danger    | `--success` tinted red variant (only for destructive confirmation) |

CTAs must be visually distinct from nav links — never rely on hover-only affordance.

**Copy (Hebrew / English):**
- "התחל בחינם" / "Start for free"
- "ראה את זה בפעולה" / "See it in action"
- "קבע הדגמה" / "Book a demo"
- "התחבר" / "Login"

---

## Do

- Use the gradient for: avatar fills, bullet dots on key-point lists, the AI badge, the wordmark gradient arc, radial glow backgrounds.
- Keep Hebrew strings authentic — take from `he.json`; never use machine-translated placeholders.
- Every surface feels lit from within by the gradient, not by an external source.
- Glass + blur for cards on dark canvas; frosted white for cards on light canvas.
- Section dividers: hairline only.

## Don't

- No pure `#000` or `#fff` — always tinted toward the brand hue.
- No cyan, neon, warm orange, or any second accent hue.
- No left-edge accent stripes — gradient bullet dots are the only accent-on-leading-edge element.
- No flat solid backgrounds — always gradient glow + subtle grid + depth.
- No stock photos, lorem ipsum, or generic placeholder cards.
- No exit animations on individual UI elements (only the final scene fade-out in video compositions).
- Don't reinvent navigation conventions — logo top-right in RTL, top-left in LTR.
- No rounded-corner card + drop-shadow as a default component — only when the design calls for it.
