---
name: Asset Overview
description: A conventional personal-finance dashboard on a grey page with white cards and a left sidebar, where every figure states how certain it is.
colors:
  accent: "#0071e3"
  accent-dark: "#2997ff"
  cash-blue: "#0a84ff"
  tw-teal: "#30b0a0"
  tw-teal-dark: "#40c8b8"
  os-violet: "#bf5af2"
  attention: "#b34700"
  attention-dark: "#ffb340"
  attention-wash: "#fff1e0"
  attention-wash-dark: "#33270f"
  up-red: "#d70015"
  up-red-dark: "#ff6961"
  down-green: "#1a7431"
  down-green-dark: "#30d158"
  page-grey: "#f5f5f7"
  page-black: "#000000"
  card-white: "#ffffff"
  card-graphite: "#1c1c1e"
  side-graphite: "#2c2c2e"
  ink: "#1d1d1f"
  ink-dark: "#f5f5f7"
  muted-ink: "#6e6e73"
  muted-ink-dark: "#a1a1a6"
  hairline: "#e5e5ea"
  hairline-dark: "#38383a"
typography:
  display:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "64px"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: "-0.035em"
    fontFeature: "tnum"
  headline:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "22px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  title:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "19px"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  value:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "34px"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "-0.025em"
    fontFeature: "tnum"
  body:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "0"
  label:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "13px"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "0"
  caption:
    fontFamily: "-apple-system, 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif"
    fontSize: "12.5px"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: "0"
rounded:
  chip: "6px"
  control: "10px"
  card: "20px"
  pill: "999px"
spacing:
  xs: "8px"
  sm: "12px"
  md: "20px"
  lg: "28px"
  page: "40px"
components:
  sidebar:
    backgroundColor: "{colors.card-white}"
    textColor: "{colors.ink}"
    padding: "28px 16px 20px"
    width: "236px"
  nav-link:
    textColor: "{colors.muted-ink}"
    rounded: "{rounded.control}"
    padding: "9px 12px"
  nav-link-current:
    backgroundColor: "{colors.page-grey}"
    textColor: "{colors.ink}"
  card:
    backgroundColor: "{colors.card-white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.card}"
    padding: "24px 28px"
  kpi-net-worth:
    typography: "{typography.display}"
    textColor: "{colors.ink}"
  kpi-value:
    typography: "{typography.value}"
    textColor: "{colors.ink}"
  badge-attention:
    backgroundColor: "{colors.attention-wash}"
    textColor: "{colors.attention}"
    rounded: "{rounded.pill}"
    padding: "3px 12px"
  badge-ok:
    backgroundColor: "{colors.page-grey}"
    textColor: "{colors.down-green}"
    rounded: "{rounded.pill}"
    padding: "3px 12px"
  chip-ok:
    textColor: "{colors.down-green}"
  chip-stale:
    textColor: "{colors.attention}"
  chip-missing:
    textColor: "{colors.muted-ink}"
  control:
    backgroundColor: "{colors.page-grey}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
    height: "40px"
  table-group-row:
    backgroundColor: "{colors.page-grey}"
    typography: "{typography.label}"
---

# Design System: Asset Overview

## Overview

**Creative North Star: "The Plain-Spoken Ledger"**

This is the category-standard finance dashboard at high craft: a grey page, white rounded cards, a left sidebar with a vertical section nav, and one very large net-worth numeral. Nothing is themed or costumed. Its single distinction is honesty: every number says how certain it is, and gaps appear where the number is (a badge on the liability card, a hatched region on the chart, a status chip per source), not in a footnote.

Density is calm and scannable, built for periodic reconciliation on a desktop. Structure comes from tonal layering (white card on grey page, no border, no shadow), a 20px gap between cards, and scale contrast (a 64px numeral against 12.5-15px supporting text). Color is scarce: grey and white (or black and graphite), one blue accent, teal and violet to tell asset classes apart, amber for "needs attention", and red and green only for price movement.

Build versus brief, stated honestly. The brief asked for light cards, a big number, an area chart, and tables; the build delivers that. It diverges from the earlier documented system and from the brief's numbers in these measured ways: sections are now carded (20px radius) on a grey ground rather than borderless on white; navigation is a sticky 236px sidebar rather than a pill track; the net-worth numeral is up to 64px (clamp from 40px), not the 56px named in the brief; spacing is a 20px card gap with 24/28px card padding rather than an 8px rhythm.

**Key Characteristics:**
- Grey page ground, white cards, no border and no shadow on ordinary cards.
- Sticky left sidebar with the title, five section links, and a status line at the bottom.
- Three-card KPI row led by a tabular-numeral net worth.
- Certainty is shown in place: attention badge, hatched estimate region, per-source chips.
- Traditional Chinese, system fonts only, light and dark follow the OS setting.

## Colors

A neutral grey-and-white field with one blue accent, two category hues, one attention hue, and a red/green pair reserved for movement. Light and dark values are separate tokens; all are CSS custom properties switched by `prefers-color-scheme`.

### Primary
- **Interface Blue** (`accent` #0071e3, dark `accent-dark` #2997ff): focus rings, selection tint, caret, the retry button. Never a fill for data.

### Secondary
- **Cash Blue** (`cash-blue` #0a84ff): bank cash in the composition bar, donut, and category chart layers.
- **Domestic Teal** (`tw-teal` #30b0a0, dark `tw-teal-dark` #40c8b8): domestic stocks.
- **Overseas Violet** (`os-violet` #bf5af2): overseas securities.

### Tertiary
- **Attention Amber-Brown** (`attention` #b34700, dark `attention-dark` #ffb340) on **Attention Wash** (`attention-wash` #fff1e0, dark `attention-wash-dark` #33270f): the liability badge, stale chips, the alert card.

### Neutral
- **Page Grey** (`page-grey` #f5f5f7, dark `page-black` #000000): the page ground (`--bg`). In light it is also the sidebar current-link fill, control fill, group-row fill, and OK badge fill (`--side`).
- **Card White** (`card-white` #ffffff, dark `card-graphite` #1c1c1e): cards and the sidebar (`--card`).
- **Chip Graphite** (`side-graphite` #2c2c2e): dark-mode value of `--side` (nav current fill, controls, group rows).
- **Ink** (`ink` #1d1d1f, dark `ink-dark` #f5f5f7) and **Muted Ink** (`muted-ink` #6e6e73, dark `muted-ink-dark` #a1a1a6): text, labels, chart axis text.
- **Hairline** (`hairline` #e5e5ea, dark `hairline-dark` #38383a): table row rules, chart gridlines, composition-bar track.
- **Rise Red** (`up-red` #d70015) and **Fall Green** (`down-green` #1a7431), with dark variants `up-red-dark` #ff6961 and `down-green-dark` #30d158: price movement only (Taiwan convention: red up, green down). Green also colors the OK chip and OK badge text.

### Named Rules
**The Movement-Only Rule.** Red and green mean price direction. State uses amber, green-with-checkmark, or muted with text, never red.
**The Grey-Ground Rule.** Depth is white card on grey page. A card never gets a border or shadow, with one exception: the alert card carries an attention-colored 1px border because it is a failure notice.
**The Three-Class Rule.** The category view uses exactly three asset-class hues (cash blue, domestic teal, overseas violet).

## Typography

**Display / Body Font:** the system stack `-apple-system, "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", sans-serif`. No web fonts, no CDN.

**Character:** one family at several weights; hierarchy comes from size and weight (700 headings and values, 600 labels, 400 body), with tabular numerals on every figure.

### Hierarchy
- **Display** (700, clamp(40px, 4.4vw, 64px), 1.05, -0.035em, tnum): the net-worth numeral. A 0.4em muted currency prefix precedes it.
- **Value** (700, 34px, 1.1, -0.025em, tnum): assets and liability figures in their KPI cards.
- **Headline** (700, 22px, -0.02em): the sidebar title.
- **Title** (700, 19px, -0.01em): card headings (`h2`), with a right-aligned 13px muted meta slot.
- **Body** (400, 15px, 1.55): base text; table cells 14px, source list 14.5px.
- **Label** (600, 13-13.5px): badges, chips, delta line, group rows; 14px muted for KPI captions.
- **Caption** (400, 12.5px): sidebar status, notes, legends, table sub-lines (12px), column heads (500, 12.5px). Chart SVG text is 11px.

### Named Rules
**The Tabular Rule.** Every amount uses tabular numerals and right alignment in tables.
**The System-Font Rule.** Nothing external is loaded; the stack above is the only face.

## Layout

A two-column shell: a 236px sticky sidebar (full viewport height, scrolls internally) and a content area (padding 32px 40px 80px, max-width 1360px). Content is a single grid with 20px between cards. Card padding is 24px 28px.

Row order: KPI row (1.5fr / 1fr / 1fr), trend card beside donut composition card (7fr / 4fr), accounts beside data completeness (7fr / 5fr), credit-card liabilities beside monthly bars (1fr / 1fr), securities table, transactions table, limits details block.

Responsive: at 1100px the KPI row becomes two columns with net worth spanning both and the trend/donut row stacks. At 900px the sidebar becomes a static top block (title, horizontally scrolling nav, status line) and the content stacks with an explicit order (alert, KPIs, completeness, trend and donut, then the rest). At 720px, optional table columns hide, a mobile sub-line replaces them, and card padding drops to 18px 16px.

## Elevation & Depth

Flat, tonal layering only. White cards sit on a grey page (graphite on black in dark); there are no shadows anywhere. The sidebar is the same card tone as the cards, separated by the grey page rather than a rule. Sticky table heads take the card color.

### Named Rules
**The Flat-By-Default Rule.** No box-shadow in this system. Depth is tone, not shadow.

## Shapes

Generous, soft forms. Cards use a 20px radius; controls and nav links 10px; focus ring 6px; badges are pills (999px); the composition bar is a 12px-tall 6px-radius track with 2px gaps; chart bars are 2px-radius; swatches and donut ring caps are circles and arcs (donut ring stroke 18px). Table rows are separated by 1px hairlines, not boxes.

## Components

### Sidebar navigation
Sticky, card-colored panel with an h1 title, a vertical grid of text links, and a status line pushed to the bottom. Links are muted 15px, 10px radius, 9px 12px padding. Hover and the current link (`aria-current`) both take the `--side` fill and ink color; the current link adds weight 600. Current state is set by a scroll spy. Under 900px it flows into a top block with horizontal nav.

### KPI cards
Three white cards: net worth (label, 64px numeral, delta line with arrow icon and a muted "versus last month-end" sub-line), assets (34px value, one-line breakdown, composition bar), credit-card liability (34px value, attention badge linking to the completeness card, certainty sentence). Labels are 14px muted.

### Badge
Pill, 13px/600. Attention variant: amber text on attention wash with a warning-triangle icon. OK variant: green text on `--side` with a check icon. Always icon plus text.

### Chip
Inline status for each data source: icon (check, triangle, dash) plus word (latest / overdue / not included), 13px/600, colored green, amber, or muted. No fill.

### Donut and composition bar
Donut: 168px SVG, 18px ring over a hairline track, centered caption and total, legend rows beneath with a 10px color dot, percent, and amount. The same three class colors drive the 12px segmented bar in the assets card.

### Trend chart
Stacked area, 82% opacity layers outlined in the card color, 11px axis text, hairline gridlines, dashed ink cursor. The estimated securities region is hatched (45-degree ink lines at about 38% opacity) with an in-chart label and a dashed divider where statement-exact data begins. Statement-arrival triangles sit under the axis. Keyboard: the wrapper is focusable; left/right step, Home/End jump; a live region announces the selection and a table below it states the same values.

### Tables
14px, full width, 1px hairline row rules, sticky head (12.5px muted, 500), right-aligned tabular numerals, group rows on `--side` fill (600, 13px), sortable columns as header buttons with `aria-sort` and an arrow icon, scroll containers capped at 440px.

### Controls
Select and search input: `--side` fill, no border, 10px radius, 40px min height, 14px. Focus ring is 2px accent with 2px offset.

### Alert card
The one bordered card: 1px attention border and wash fill, attention-colored heading, collapsible details per failed source.

## Do's and Don'ts

### Do:
- **Do** put depth in tone: white card (#ffffff) on grey ground (#f5f5f7), graphite (#1c1c1e) on black in dark.
- **Do** show certainty in place with icon plus text (badge, chip, hatch with label).
- **Do** use tabular numerals and right alignment for every amount.
- **Do** keep red and green for price movement and pair them with an arrow icon and sign.
- **Do** use only the three asset-class hues in the category view.
- **Do** keep placeholder or redacted values in docs and captures.

### Don't:
- **Don't** add shadows or borders to ordinary cards.
- **Don't** use amber for anything other than stale, incomplete, or failed data.
- **Don't** load web fonts, icon fonts, CDNs, or any external resource.
- **Don't** let color be the only carrier of a state.
- **Don't** show real amounts, account numbers, names, or holdings in docs or review captures.
