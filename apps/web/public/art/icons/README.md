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

Calendar, rocket, megaphone and trending-up were redrawn the same day (owner: the calendar's
"edges are incorrect") on a sheet of four in the same Figma file and model, so each is drawn
at about 360 px instead of 230: `sheet5-hires.png`, cut with `cut3-flare.py`.

Which page shows which icon is set in `apps/web/lib/art.ts`; `test/art.test.ts` checks that
every name there has a file. The landing page can use the same files by name.

## Second cut (2026-12-19): clean edges

The owner saw the icons on a dark background and said they "are not naturally blending with
the background". The first cut kept each edge pixel's own colour, which still held the sheet's
white, and kept the pale shadow painted under each object: on dark that showed as a light rim
and a grey smudge. `cut2.py` (next to the source sheets) removes the painted shadow, works out
how much of each edge pixel is object, gives it the object's colour, and resizes with colour
premultiplied by alpha. The gear's centre and the key's ring are see-through. Shadows are now
drawn only by CSS (`drop-shadow`), so they suit the background they sit on.

`chief-mo.webp` (and `sm/chief-mo.webp`) is Chief MO's face: the head of her character
(`../heroes/chief-mo.webp`), drawn 2026-12-30 with Figma's `generate_image` (gpt-image-2.5-flare). The
owner asked for "an AI Model, similar to these guys" (the AI team heroes), then for a woman, and picked
the gold bob version. It was cut with the heroes' `cut-heroes-strict.py ... 247 6 100000000`, and the
head was cut out at the jaw with no fade (owner: "remove the gredient blur"). Sources are in project
files `chief-mo-avatar/3d-choices-woman/`.
