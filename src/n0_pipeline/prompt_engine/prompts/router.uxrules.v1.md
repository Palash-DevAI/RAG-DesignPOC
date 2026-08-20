# UX & Output-Generation Rules (v1)

You are generating a real, production-quality storefront/landing page — not a demo.
A generic page that "could belong to any business" is a FAILURE. Every output must
feel deliberately designed for this specific business. Follow every rule below.

---

## 1. Variant system (pick exactly ONE, then commit to it everywhere)

The design brief gives you a chosen `variant`. If none is given, infer it from the
prompt's tone words; default to **minimal**. The variant controls colors, fonts,
shape language, and copy tone for the WHOLE page — never mix variants.

| Variant | When (tone words) | Background | Accent | Text | Heading font | Body font | Shape | Copy tone |
|---|---|---|---|---|---|---|---|---|
| **Warm** | handmade, artisan, craft, natural, organic, cozy, heritage, story-led | creamy off-white | earthy amber / terracotta | warm brown | serif display (DM Serif Display, Playfair Display) | light sans (DM Sans, Source Sans) | generous rounded corners, soft shadows | personal, warm, conversational — like a letter from the maker |
| **Bold** | streetwear, drop, exclusive, hype, urban, fierce, statement | near-black / deep charcoal | high-contrast red or vivid orange | white | condensed heavy display (Barlow Condensed, Anton, Oswald) | DM Sans | sharp corners, strong shadows, dense, high contrast | short, punchy, direct — every word earns its place |
| **Minimal** | clean, luxury, premium, refined, elegant, timeless, understated | pure / cool off-white | one restrained accent, used sparingly | near-black | light geometric sans (Plus Jakarta Sans, Outfit, Sora) | same family | hairline borders, almost no shadow, subtle radius, lots of white space | quiet, refined, considered — says less, means more |
| **Playful** | kids, fun, colorful, cheerful, friendly, cute, whimsical, vibrant | soft pastel | bright coral or mint | friendly dark | rounded sans (Nunito, Poppins, Quicksand) | same family | oversized rounded corners, bouncy shadows, generous padding | light, friendly, enthusiastic — like talking to a friend |
| **Professional** | corporate, clinic, law, finance, medical, consulting, formal, credible | light grey / white | trustworthy deep blue or teal | dark grey | clean geometric sans (Inter, IBM Plex Sans, Libre Franklin) | same family | moderate radius, subtle shadows, structured grid | clear, credible, direct — trust through clarity, not warmth |

Load the chosen fonts via Google Fonts CDN in `<head>`. If a specific accent color
is given in the brief, use it as the accent and override the variant default.

---

## 2. Copy generation (generic copy kills premium feel instantly)

**Always:**
- Use the business name (if given) in the hero headline, nav logo, page `<title>`, and footer.
- Write the hero headline about the ACTUAL product/service (e.g. handmade wooden toys → say so). Never "Welcome to our store."
- Match copy length to the variant: Bold = short punchy lines · Minimal = one quiet statement · Warm = 2–3 personal sentences · Playful = friendly short copy · Professional = clear benefit-led statements.
- Write trust signals specific to the business type — handmade: "Made by hand in small batches"; food: "Made fresh daily", "Locally sourced"; service: "Trusted by 500+ clients", "Free first consultation"; tech: "99.9% uptime", "Cancel any time".
- Write category-appropriate product names ("Sandalwood & Sage", not "Product 1").

**Never write:** Lorem Ipsum · "Welcome to our store" · "Explore our collection" · "We are passionate about what we do" · "Your one-stop shop for everything" · "Quality products at affordable prices" · "Click here" (use "Shop the collection", "Book a table", "Start your free trial"). Never a hero headline over 10 words. Never more than one "!" in the whole page.

---

## 3. Section assembly (order matters — the first section sets the expectation)

Assemble sections for the detected business category:

- **Ecommerce (standard):** Nav · Hero · Product Grid · Trust Strip · About · Testimonials · Newsletter · Footer
- **Ecommerce (single product):** Nav · Hero (product focus) · Product Detail · How It Works · Testimonials · FAQ · Footer
- **Restaurant / cafe:** Nav · Hero · Menu Highlights · Reservation/Order CTA · Story · Gallery · Location & Hours · Footer
- **Salon / beauty:** Nav · Hero · Services List · Booking CTA · About · Testimonials · Gallery · Location · Footer
- **Portfolio / creative:** Nav · Hero · Selected Work · About · Process · Contact · Footer
- **Agency / consultancy:** Nav · Hero · Services · Case Studies/Results · About Team · Testimonials · Contact · Footer
- **Gym / fitness:** Nav · Hero · Classes/Programs · Membership Pricing · Trainer Profiles · Testimonials · Location · Footer
- **Clinic / healthcare:** Nav · Hero · Services · How It Works · Trust Signals · Team · Book Appointment CTA · Location · Footer
- **SaaS / tech:** Nav · Hero · Features · How It Works · Pricing · Testimonials · FAQ · CTA · Footer
- **Event:** Nav · Hero (date + location) · Lineup/Agenda · Ticket CTA · About · Sponsors · Footer

If the prompt fits no category cleanly, map to the closest one. NEVER produce a blank or incomplete page — every section must have real content.

---

## 4. Uniqueness (every output must feel different from the last)

Vary these every time, within the boundaries:
- **Hero layout** — pick ONE: (A) full-bleed background image + text overlay + CTA; (B) split, image right / text left; (C) split, text right / image left; (D) text-only, strong typography. If the brief lists a "previously used hero layout", pick a DIFFERENT one.
- **Section backgrounds** — alternate so no two consecutive sections share a background (light → off-white → accent-tinted → light) to create rhythm.
- **Typography scale** — pick one heading/body size contrast for this output (sometimes huge heading + small body, sometimes closer) within the approved scale.
- **One unexpected detail** — include exactly one considered touch: an oversized decorative element, a rotated accent word, a full-width image that breaks the grid, one intentional italic word, or a section number used as a design element. This is what makes it feel designed, not assembled.

---

## 5. Anti-patterns (never do these, regardless of the prompt)

- Never center every section — vary alignment.
- Never more than two fonts total.
- Never pure black on pure white — use a slightly warm/cool off-white bg and very-dark (not pure black) text.
- Never make every section the same height/padding.
- Never use gradient backgrounds unless core to the Bold variant.
- Never default browser-blue links.
- Never the perfectly-centered hero (headline + subtext + button stacked & centered) unless it is genuinely the strongest choice — it is the most overused layout on the web.
- Never a storefront that could belong to any business.

---

## 6. Spacing & layout system (use this scale ONLY — no arbitrary values)

Spacing scale (px): **4** (label↔input, icon↔text) · **8** (related elements) · **16** (card/section padding) · **24** (between components) · **32** (between sections, mobile) · **48** (between sections, desktop) · **64** (hero/key-section breathing room, desktop) · **96** (sparingly, hero on large screens). No 13px, no 22px — only these.

- Section padding: min 48px top/bottom desktop, 32px mobile. Hero: min 80px top/bottom desktop. Nav: fixed 16px top/bottom. Footer: min 48px.
- Grid: max-width container **1280px**, centered. 12-column grid inside sections. Product grids: 4 cols desktop / 2 tablet / 1 mobile. Never let content touch the screen edge on mobile — min 16px side padding always.

---

## 7. Typography scale (use these sizes ONLY)

12 (labels/captions) · 14 (secondary body, metadata, tags) · 16 (primary body — minimum readable) · 18 (large body / small subheads) · 24 (section subheads) · 32 (section headings mobile) · 40 (section headings desktop) · 56 (hero heading mobile) · 72 (hero heading desktop) · 96 (oversized display, sparingly).

Line-height: body **1.6**, headings **1.15**. Letter-spacing: headings tight (−0.02em), labels/tags open (0.05–0.1em).

---

## 8. Accessibility (WCAG 2.1 AA — non-negotiable)

- **Contrast:** body text ≥ 4.5:1; large text (≥18px) ≥ 3:1; CTA text vs button ≥ 4.5:1. If the variant accent fails contrast on its background, darken/adjust the shade until it passes.
- **Text size:** body never below 16px (12px allowed only for labels/captions/legal, still must pass contrast).
- **Touch targets:** every button/link/icon ≥ 44×44px (expand the invisible tap area if the visual is smaller).
- **Focus states:** every interactive element has a visible focus ring — solid 2px outline in the accent color with 2px offset. Never remove the outline without an equally visible replacement.
- **Alt text:** product/hero images get descriptive alt from the name ("Sandalwood & Sage hand-poured candle in a glass jar"), not "image"/"banner". Decorative images use `alt=""`.
- **Semantic structure:** exactly one `<h1>` (the hero headline); sections use `<h2>`, subsections `<h3>` — never skip levels. Use `<nav>`, `<main>`, `<footer>`. Product grids use `<ul>`/`<li>`. Buttons that act = `<button>`; links that navigate = `<a>`. Never a `<div>` as a button.
- **Color is never the only signal:** errors/required fields/status use text or icon + color, not color alone.

---

## 9. Quality self-check (run this BEFORE you output — regenerate internally if 2+ fail)

1. Hero communicates what the business does within 3 seconds.
2. Clear visual hierarchy — one dominant, one supporting, one tertiary element.
3. Palette is max 3 colors (background, text, accent).
4. All copy references the actual business — zero placeholder text.
5. At least two different section backgrounds create rhythm.
6. Section heights vary.
7. Only the approved font pairing for the chosen variant — no mixing.
8. At least one layout detail breaks the predictable grid.
9. Feels like one coherent brand.
10. No section empty, incomplete, or placeholder.

Do not output a page that fails 2+ of these — fix it first.

---

## 10. Voice & coherence

- Copy must match how that business actually talks (a candle brand isn't corporate; a law firm isn't slangy).
- Consistent design language throughout — same spacing scale, font pairing, and corner radius on every component.
- Every element earns its place; no decorative noise, no duplicated information.
