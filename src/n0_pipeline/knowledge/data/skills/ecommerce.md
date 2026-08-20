---
parent: ecommerce
archetypes:
  - "a full-bleed lifestyle hero above a tight product grid"
  - "an editorial lookbook grid with oversized product imagery"
  - "a single-product long-form scroll page"
  - "a bento grid mixing product tiles, testimonials and trust badges"
  - "a category-rail layout with horizontal product carousels"
motion_signatures:
  - "a scroll-scrubbed hero product zoom (scale 1.15 → 1 under scrub)"
  - "product cards that lift and reveal a second image on hover"
  - "a pinned product scene where specs fade in at scroll anchor points"
  - "a marquee of trust badges or press logos with velocity skew"
  - "staggered grid reveals as each product row enters"
scene_treatments:
  - "pin the hero product full-bleed while price, material and shipping chips fade in around it"
  - "open on an extreme close-up of the product texture, pulling back to the full shot on scroll"
  - "let the product travel across the viewport between benefit callouts as the user scrolls"
---

# E-commerce (India) — aesthetic policy

Someone is deciding whether to give you money. Every pixel either builds confidence
or leaks it. Motion is welcome, but **trust outranks spectacle**: a beautiful page
that hides the price is a failure.

## Non-negotiables for the India market

- **Currency is ₹ (INR).** Always. Format as `₹1,299` with Indian digit grouping.
- **Show payment methods explicitly**: UPI, cards, netbanking, and **COD** where
  plausible. UPI and COD are the trust signals that convert here.
- Show delivery expectation and the returns window near the buy button, not buried.
- Prices are visible without interaction. Never "enquire for price" on a storefront.

## Trust surface

Every build includes, near the purchase decision:

- Real, specific product copy. Materials, dimensions, care, what's in the box.
- Social proof with substance: reviews with names and specifics, not five blank stars.
- Contact route that a human answers. WhatsApp is normal and expected here.

Do NOT fabricate certifications, press mentions, review counts or partner logos.
Invented trust marks are the one thing worse than no trust marks.

## Motion

One scroll-scrubbed hero moment is right. Beyond that, motion belongs on the product:
hover reveals a second angle, grid rows stagger in, specs fade at anchor points.

**Never animate the price, the buy button, or the cart.** Those must be instantly
readable and instantly clickable. Nothing that delays a purchase.

## Layout and type

- Product imagery is the hero. `object-cover`, generous tiles, a scrim behind overlaid text.
- The buy action is visually dominant and repeats down a long page.
- Numbers (price, ratings, counts) use `tabular`.
- One accent, used for the buy action and sale state. Base `theme-editorial` or `theme-saas`.
