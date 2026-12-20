# Gold and emerald 3D icons

The app's own icon set, made for this product on 2026-12-19. The owner asked for premium,
true 3D icons in emerald green and gold, larger, and shared a reference style (soft 3D
objects, with gold where such sets use white).

How they were made: generated with Figma's AI image tool (model `gpt-image-2.5-flare`) in
the owner's Figma account, as four sheets of 16, 16, 16 and 9 objects on a plain or
transparent background, then cut out one by one (background removed, trimmed, centred on a
square with a little room) and saved as WebP with transparency: 256 px here (shown at up to
112 px), and 64 px copies in `sm/` for the menu (shown at 28 px). Under Figma's AI terms the
generated images belong to the account that made them. The source sheets and the cutting
script are kept in the project files (`app-3d/source-sheets/`).

Re-cut on 2026-12-20 with `cut3.py` (same folder) after the owner found the edges rough: the
edge is refined at four times the size (smoothed, pulled in slightly, stray specks removed) and
the picture lightly sharpened. The art itself is unchanged.

Which page shows which icon is set in `apps/web/lib/art.ts`; `test/art.test.ts` checks that
every name there has a file. The landing page can use the same files by name.
