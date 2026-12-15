# DESIGN.md

Design system for the Ten Agent Team control room, produced with the
Designer agent method and used by web/style.css.

## Principles
- Professional, calm, dense where operators need density.
- Native Arabic RTL with complete English. One working accent color.
- No purple. No gradients. Gold for one element per screen at most.
- Every screen: loading, empty, error, offline, stale, permission denied states.

## Colors
- Canvas: #0a1628
- Surface: #12233d
- Surface muted: #1a2f4d
- Text: #f2f6fb
- Muted: #a9bcd3
- Border: #27405f
- Accent (only working color): #0e7c7b
- On accent: #ffffff
- Gold (one element per screen): #c9a227
- Danger: #d64545
- Success: #2e9e6b

## Typography
- Family: system-ui, "Segoe UI", Tahoma, sans-serif
- Base 16px, small 13px, title 24px

## Spacing and radius
- Space: xs 4px, sm 8px, md 16px, lg 24px, xl 40px
- Radius: sm 6px, md 10px, lg 16px

## Components
- Button primary: accent background, on-accent text, radius md, min height 44px.
- Card: surface background, border, radius lg, padding lg.
- Input: surface muted background, border, visible focus ring in accent.
- Badge: muted text on surface muted, radius sm, status colors for done,
  failed, pending, and running.
- List row: surface muted, border, radius md, status badge at the end.

## Accessibility
- Text contrast at least 4.5 to 1. Focus always visible.
- Touch targets at least 44px.
- Direction flips fully for Arabic RTL, including layout order.
