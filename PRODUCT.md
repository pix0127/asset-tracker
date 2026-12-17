# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Existing static HTML + vanilla JS + hand-written SVG charts, served by a stdlib Python `http.server` bound to 127.0.0.1. User decision: may split into multiple CSS/JS files, but no external services (no CDN, no third-party packages, no network calls from the page).

## Users

One person in Taiwan tracking their own money. Opens the page on a desktop browser roughly weekly or monthly to reconcile: how much do I have in total, and what is it made of. Phone is an occasional glance, not the primary device. Reads Traditional Chinese.

## Product Purpose

Consolidate assets and liabilities from many Taiwanese banks and brokers into one page without any manual entry. Data comes from the bank and brokerage e-statements that arrive in the user's Gmail (PDF attachments, parsed locally), plus a once-a-day public price fetch for listed securities. Success: the user opens the page, sees their total net worth immediately, and trusts what it says because the page is honest about which numbers are exact and which are estimated or missing.

## Positioning

A personal ledger that never asks for typing and never overstates its certainty. Neighbouring finance apps hide data gaps; this one treats data completeness (freshness per source, estimated versus statement-exact, what is not included) as a first-class part of the number.

## Operating Context

- Sources: monthly bank statements (month-end balances only), credit-card bills, brokerage monthly statements, brokerage daily statements (domestic stock inventory, sent only on trading days), overseas securities monthly statements.
- Prices: closing prices from public exchange data and a public quote service, fetched once a day after the Taiwan market closes.
- Bank balances are month-end snapshots; securities share counts before the earliest statement are back-filled from the earliest known inventory; the page shows only statements that were actually received and parsed, and statements that were received but could not be parsed are listed as not ingested.
- Runs locally only; the data is real personal finance and must never be published or sent to external services.

## Capabilities and Constraints

- Net worth, assets, liabilities; asset composition over time by category, by institution, or by individual account or holding; per-day breakdown readout on hover or click.
- Account table, credit-card liabilities, securities holdings with price date, monthly income and spending, recent transactions with a category filter, a list of statements that could not be ingested.
- Terminology: 淨資產, 資產, 負債, 現金（銀行）, 國內股票, 海外證券, 內部轉帳, 證券交割.
- Not included and must stay visibly disclosed: accounts with no received and parsed statement, any margin debt, cost basis and profit/loss (deliberately not tracked).
- Data availability is uneven in time: cash only changes at statement dates; securities change daily.

## Brand Commitments

Standing preference (user chose the category standard after seeing four directions twice): a conventional personal-finance dashboard — light cards, big net-worth number, area chart, tables — executed at the highest craft, not a themed or costumed world. No decorative metaphors. Taiwan convention applies to price movements: red = up, green = down; colour must never be the only carrier of a state.

## Evidence on Hand

Real data exists only in the local database and must not be copied into any file in this repository. Redacted statement samples live in `samples/`. No testimonials, benchmarks or external claims exist and none should be invented.

## Product Principles

1. The total comes first: the first thing visible is how much the user has.
2. Honesty is part of the number: every figure carries its freshness and certainty where it appears, not in a footnote.
3. Never ask the user to type; the page only shows what the statements and public prices support.
4. Private by construction: local only, no external requests from the page, no real figures in any file that is shared or committed.
5. Calm, scannable, built for periodic reconciliation rather than constant monitoring.

## Accessibility & Inclusion

Traditional Chinese interface. Charts must be usable by keyboard and not rely on hue alone. Light and dark colour schemes follow the system setting.
