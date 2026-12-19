# 3D icons and illustrations

These pictures are Microsoft's **Fluent Emoji** in their 3D style, from
<https://github.com/microsoft/fluentui-emoji> (commit `1ffb34c`, read 2026-12-19),
released under the MIT licence (copy in `LICENSE` here). The landing page uses the
same set, so the app and the public page look alike.

How they were made: each `assets/<Name>/3D/<name>_3d.png` (256 px) was resized with
Pillow (Lanczos) and saved as WebP: 160 px here (shown at up to 80 px), and 48 px in
`sm/` for the menu (shown at 20 px). Names are the emoji names in kebab case.

Which page shows which picture is set in `apps/web/lib/art.ts`. To add one, add the
WebP here and its name to `ART` there; `test/art.test.ts` checks every name has a file.
