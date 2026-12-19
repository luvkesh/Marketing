# Gold and emerald icons

The app's own icon set, made for this product on 2026-12-19 (owner asked for premium,
golden and emerald icons in larger sizes). Each icon is an emerald tile with depth, a gold
rim and gloss, and a gold embossed symbol. Files are SVG (about 2–4 KB each), sharp at any
size, so the same file serves the menu (28 px) and page pictures (96 px and up).

`apps/web/scripts/make-art.mjs` draws them; run `node apps/web/scripts/make-art.mjs` after
changing its list. The symbols' line drawings come from Lucide (ISC licence, copy in
`LICENSE-lucide`), already a dependency of the app. The tile, colours and effects are ours.

Which page shows which icon is set in `apps/web/lib/art.ts`; `test/art.test.ts` checks that
every name there has a file. The landing page can use the same files by name.
