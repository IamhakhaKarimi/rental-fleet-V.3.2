# Product

## Register

product

## Users

Staff of a Balkan car-rental business — owners (super-admin), agency managers
(admin), and front-desk agents (the `employer` role, labelled "Agent"). They work
on desktop at the counter and on phones in the lot. Visitors get a read-only browse
view. The job: book and return vehicles, track who has which car and when it is due,
chase overdue returns, issue invoices, and read the finances — fast, in their own
language (TR/EN/DE/IT/ES/SQ).

## Product Purpose

A single-page fleet console (Streamlit, SQLite) that runs the day-to-day of the
rental business: fleet inventory, rentals, customers, the occupancy timeline, and
finance. Success = a counter agent can see availability, book a car, and hand over a
correct printed invoice in under a minute, and an owner can read true P&L without a
spreadsheet. It self-bootstraps its own database and seeds itself on first run.

## Brand Personality

Calm, precise, professional. Three words: **quiet · exact · trustworthy.** The
interface should feel like an instrument the staff trust, not a marketing surface.
Tone is plain and operational. Visual voice is Gemini-style monochrome minimalism —
one ink colour doing the work, status carried by restrained tints, never by
decoration.

## Anti-references

- Loud SaaS dashboards with gradient hero-metric cards and rainbow status chips.
- Heavy skeuomorphic "scheduler" UIs that drown data in chrome.
- Nested cards, side-stripe accent borders, tracked uppercase eyebrows.
- Anything that needs a colour legend to be read at a glance.

## Design Principles

1. **The data is the interface.** Chrome recedes; vehicle rows, bars, and numbers
   are the figure. Status reads from one restrained tint, not a palette.
2. **Legible at the counter and in the lot.** Contrast ≥4.5:1, tabular numerals for
   dates/money, works on a phone without pinch-zoom.
3. **One ink, many weights.** Monochrome first; colour is a signal reserved for
   due-soon/overdue, never decoration.
4. **Honest money and time.** Cents end-to-end, ISO dates, no rounding theatre.
5. **Same component everywhere.** Booking panel, invoice, timeline reused with one
   styling vocabulary so staff never relearn a screen.

## Accessibility & Inclusion

- WCAG AA targets: body text ≥4.5:1, large/bold ≥3:1; status never encoded by colour
  alone (label + tint together).
- `prefers-reduced-motion` honoured on every transition (already wired in the
  timeline and theme).
- Six UI languages with identical key-sets; per-user language, RTL not currently
  required.
- Night mode palette must keep status tints distinguishable on dark surfaces.
