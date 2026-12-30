# AI team superheroes

One 3D character per AI specialist on the landing page's team carousel (`TEAM[].hero` in
`apps/web/lib/site-showcase.ts`). Owner, 2026-12-20: "a left / right carousel where each agent is a
different AI superhero - performing 1 task like an expert", in the green and gold style of the
approvals team picture.

- Drawn with Figma's `generate_image` (one image per character, 11 runs, 2026-12-20, in the
  project's Figma file), on plain white.
- Cut out with `cut-heroes.py` (the icons' cut3 matte, plus enclosed white gaps removed and feet
  set on the bottom edge), 560 px WebP. Sources and script: project files `app-3d/heroes/`.

Second drawing (owner, 2026-12-20 07:34Z: "each bot should have different look, clothing, eye
wear, etc."): 11 more runs, each specialist with its own build, outfit and eyewear (general's coat,
safari explorer, tweed detective, scout, poet, hoodie, knight, aviator, cardigan, lab coat, butler).
The ones with white clothes (data, assistant, social, seo, copywriter, community) are cut with
`cut-heroes-strict.py ... 247 6 100000000`: only pure white touching the edge is background, so
white coats, gloves and shoes stay.

`chief-mo.webp` is Chief MO, the CMO who leads the team. The owner asked for her to be "an AI Model,
similar to these guys" (2026-12-30), then for a woman "coz the website narrator and voices in videos
is female", and chose the gold bob, emerald blazer dress and tablet. It was drawn with the same Figma
tool and cut the same strict way. Sources are in project files `chief-mo-avatar/3d-choices-woman/`.
Her head is the app's Chief MO icon.
