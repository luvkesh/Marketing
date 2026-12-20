# AI team superheroes

One 3D character per AI specialist on the landing page's team carousel (`TEAM[].hero` in
`apps/web/lib/site-showcase.ts`). Owner, 2026-12-20: "a left / right carousel where each agent is a
different AI superhero - performing 1 task like an expert", in the green and gold style of the
approvals team picture.

- Drawn with Figma's `generate_image` (one image per character, 11 runs, 2026-12-20, in the
  project's Figma file), on plain white.
- Cut out with `cut-heroes.py` (the icons' cut3 matte, plus enclosed white gaps removed and feet
  set on the bottom edge), 560 px WebP. Sources and script: project files `app-3d/heroes/`.
