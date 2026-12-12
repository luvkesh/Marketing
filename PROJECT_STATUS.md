# Project Status

Last updated: 2026-12-12 · Current phase: **P0 Architecture & engineering design (draft complete, awaiting review)**

## Completed
| Item | Verification |
|---|---|
| PRD restated as numbered requirements with traceability | PRODUCT_REQUIREMENTS.md |
| All 21 Section 28 documents drafted | `docs/` + root |
| Diagrams: system, ERD (4), agents, workflow + state machine, governance, ads optimization, navigation, phase dependencies | `docs/diagrams/*.md` (Mermaid source) and `docs/diagrams/rendered/*.svg`. All parsed and rendered by mermaid-cli 11 |
| Dependency-based backlog: P1–P2 to task level with acceptance criteria, P3–P9 to epic level | ENGINEERING_BACKLOG.md |
| Phase acceptance criteria | DEVELOPMENT_ROADMAP.md |

## Current
- Decisions recorded 2026-12-12: OD-01, OD-05, OD-10 decided; OD-09 partly decided.
- Aertrip review of Phase 0 documents and the open decisions below.

## Outstanding (before P1 coding)
- P0-04 resolve blocking open decisions (marked ★).
- P0-05 register developer apps and start business verification with Meta, Google (Ads developer token, OAuth consent), LinkedIn, TikTok and X. These reviews are the longest external lead time.
- P0-06 choose the repository and commit these docs.
- Each ADR moves from Proposed to Accepted after review.

## Blockers
- Repository not chosen yet (decision card posted in thread).
- Open decisions ★ below.

## Known issues / limitations of this draft
- Integration rows are from public docs as of Dec 2026 and must be re-validated per connector (INTEGRATION_MATRIX.md §7).
- Effort estimates assume ~4 engineers + 1 designer; no calendar dates assigned (per PRD).
- Cost model has structure only; unit prices are to be measured in P2.
- No code exists. Nothing is implemented, simulated or live.

## Open decisions
| ID | Decision | Why it matters | Proposed default |
|---|---|---|---|
| ✅OD-01 | First tenant | — | **Decided 2026-12-12**: the product is a separate SaaS, independent of Aertrip. Aertrip is customer #1 (design-partner tenant) and has no special code paths. |
| OD-02 | Agency / white-label operation needed early? | Cross-org membership model | Later (P9); data model already allows it |
| OD-03 | Business model and pricing (seats, brands, AI credits) | Billing design, per-org AI caps | Tiered + metered AI credits |
| OD-04 | Paid data providers for research/SEO/social listening (e.g. DataForSEO, Semrush, Ahrefs, Brandwatch) | Research quality vs cost; PRD forbids scraping against terms | Decide in P3 with budget |
| ✅OD-05 | Launch markets and first-wave channels | — | **Decided 2026-12-12**: India first, most prominent channels first. Proposed order: Instagram, YouTube, Facebook, LinkedIn, X; TikTok excluded (unavailable in India). Languages: English + Hindi first. See OD-15 for WhatsApp. |
| ★OD-06 | Identity provider | P1 auth | Recommended: WorkOS AuthKit (free to 1M MAU incl. MFA; enterprise SSO billed only per connection when a customer needs it). Alternatives: Clerk, Auth0, Keycloak (self-hosted) |
| OD-07 | Data residency / hosting region | DPDP / GDPR exposure | Single region close to first tenant; cells in P9 |
| OD-08 | Allowed AI providers and data-retention terms per tenant | Gateway config, contracts | Multi-provider; zero-retention enterprise terms where available |
| ★OD-09 | Cloud provider | Infra & cost, India data residency | Partly decided 2026-12-12: **Temporal Cloud now, self-host later**. Cloud still open; proposal: AWS ap-south-1 (Mumbai) |
| ✅OD-10 | Team and working model | — | **Decided 2026-12-12**: AI writes the code; one human (the founder) reviews and merges. CI is treated as the second reviewer. |
| OD-11 | Default definitions: qualified lead, CAC cost scope, attribution window | KPI defaults | Configurable per org; defaults documented in KPI registry |
| OD-12 | Email service provider | P6 | Decide in P5 |
| OD-13 | Legal counsel for privacy, AI-content labelling, ad disclosure in launch markets | Policy rules | Needed before P5 |
| OD-15 | Add WhatsApp Business (Cloud API) as a channel? Not in the PRD but central to marketing in India | Channel scope, Meta approval, template-message costs | Propose adding to wave B as a broadcast/community channel |
| OD-14 | Figma design library wanted, or code-first design system only? | Design workflow | Code-first (Storybook); Figma optional |

## Interpretations awaiting confirmation
See PRODUCT_REQUIREMENTS.md §6: Company=Organization with Brands under it; agents as logical roles in workflows; Level 5 cannot change governance; Reddit/Snapchat organic start in assisted mode; objective sliders store raw importance and always save normalized weights (the 280% mock normalizes to 1.8 / 1.8 / 35.7 / 35.7 / 25.0%).
