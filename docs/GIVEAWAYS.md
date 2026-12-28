# Lucky Draw: giveaways on a post

Code: `apps/api/src/mos/giveaways` (rules, draw, service), `apps/api/src/mos/api/giveaway_routes.py`,
web `app/o/[org]/b/[brand]/giveaways` and the public record `app/pay/draw/[token]`.

## What it does

1. A brand opens a giveaway on one of its published Instagram or Facebook posts: prize, what it
   is worth, when entries open and close, an optional keyword, tags (Instagram only), accounts
   that may not win, age, who may enter, days to claim, who pays the tax.
2. The rules text is written then and never changes. A random secret is made; its SHA-256
   (the fingerprint) is in the rules and on the public record from that moment.
3. People enter by commenting. A comment counts when it is a top-level comment made inside the
   window, has the keyword and enough `@` tags if asked, is not by the brand's own account or
   an excluded one. One entry per person: their first comment that counts.
4. After entries close, and once the post's comments have been read again after the close, a
   person presses Draw. The entry list is frozen, the secret is revealed and the winners are
   picked. A winner who does not reply or does not qualify is set aside with a reason, which
   draws the next round from the same secret.

Nothing is posted or messaged for the brand: there is no external action, so the Action Gateway
has nothing to evaluate. Giveaway entries are not lead signals.

## The draw (anyone can run it again)

- `seed`: 64 hex characters; `seed_hash` = SHA-256 of the seed's text.
- Each entry is named by `entry_hash` = SHA-256 of the platform's comment id.
- `entries_hash` = SHA-256 of the lines `"<position>:<entry_hash>"` joined by `\n`, positions 1, 2, ...
- Round `r` picks from the positions not yet picked, in order. For `k` = 0, 1, ...:
  `h` = SHA-256 of `"<seed>:<entries_hash>:<r>:<k>"` as a 256-bit number; the first `h` below
  the largest multiple of the count left gives the index `h mod count`.

The public record runs these steps again in TypeScript (`apps/web/lib/giveaways.ts`
`checkDraw`), not with the Python that drew, and gives a short Python program to run at home.

## Rules we follow, and where they come from (read 2026-12-28)

- Instagram promotion guidelines (help.instagram.com/179379842258600, summarised by Gleam):
  each entrant releases Instagram, the promotion says it is not sponsored, endorsed or
  administered by, or associated with, Instagram; no inaccurate tagging; the organiser owns the
  official rules and eligibility.
- Facebook Pages promotion terms (Meta's Pages, Groups and Events policies; ShortStack's
  summary checked 2026-11-04): the same release and acknowledgement; a promotion must not
  require or reward sharing, reposting or tagging others; "like the page to enter" is not
  allowed; comment-to-enter is fine. So tags are refused on Facebook (`mentions_not_allowed`).
- India: a draw where entrants pay or must buy is a lottery (Lotteries (Regulation) Act 1998
  ss.4-5; Bharatiya Nyaya Sanhita 2023 s.297). Consumer Protection Act 2019 s.2(47)(iii)(b)
  makes a contest or lottery to promote sales an unfair trade practice, and (iii)(c) withholding
  the final results. Prize Competitions Act 1955 covers puzzle contests. So entry is free, needs
  no purchase, and the result is public.
- Tax: Income-tax Act 2025 s.393(3) (was s.194B of the 1961 Act), from 1 April 2026: 30% tax
  is deducted from a prize worth more than ₹10,000; a prize in kind at market value, with the
  tax paid before the prize is given. The rules say so only for an INR prize over ₹10,000.

These are summaries for building the product, not legal advice; a brand running a large or
unusual promotion should check with its own adviser.
