# Security and Governance Architecture

Status: Phase 0 draft v0.1. Diagram: `diagrams/05-approval-governance.md`.

## 1. Threat model (top risks)
| # | Threat | Primary controls |
|---|---|---|
| T1 | Cross-tenant data access (bug or agent) | RLS, OrgContext, scoped vector search, isolation tests |
| T2 | Prompt injection from web pages, comments, docs leads agent to exfiltrate data or trigger actions | Agents have no side-effect tools; untrusted content labelled; tool whitelist; Action Gateway deterministic; output filters |
| T3 | Runaway spend | Atomic reservations, hard limits, platform-side caps, pause, anomaly alerts |
| T4 | Unauthorized publishing / brand damage | Approval policies, QA gates, autonomy levels, emergency pause, delete-where-permitted |
| T5 | Credential theft | Vault (KMS-encrypted), short-lived tokens, never in prompts/logs, least-privilege scopes |
| T6 | Insider/admin abuse | Separate admin audience, just-in-time access, audit chain |
| T7 | Webhook spoofing | Signature verification, replay window, inbox dedup |
| T8 | Malicious uploads | Type sniffing, size limits, AV scan, image re-encode, no SVG script, isolated processing. Knowledge uploads (P1): presigned POST policy, server-side size/type re-check, DOCX zip-bomb and path checks, clamd scan failing closed, HTML served only as a text attachment |
| T9 | Fabricated metrics | Measurement independence, numeric-claim guard, provenance |
| T10 | Supply chain | Dependency pinning, SCA, SBOM, signed images |

## 2. Identity and access
- OIDC IdP (OD-06: WorkOS / Auth0 / Keycloak / Cognito). MFA required for Owner/Admin/Approver. SSO/SAML + SCIM in P9.
- **MFA step-up (built, backlog 1.2.8):** sensitive changes need a sign-in with a second factor within the last 5 minutes (`MOS_STEP_UP_MAX_AGE_SECONDS`). The API reads `auth_time`, `acr` and `amr` from the access token (RFC 9068 §2.2.1); a second factor is an `acr` in `MOS_STEP_UP_ACR_VALUES` or an `amr` method in `MOS_STEP_UP_AMR_VALUES` (default `mfa`). Otherwise it answers 401 `insufficient_user_authentication` with the RFC 9470 `WWW-Authenticate` challenge (`max_age`, and `acr_values` when configured), and the web app signs the person in again with `prompt=login`, that `max_age` and `MOS_OIDC_STEP_UP_ACR_VALUES`, then returns them to the page. The check runs after the change is validated and authorized, inside its transaction, so people are asked only when the change would otherwise go through, and nothing is saved without it. Sensitive so far: raising a model spend limit, saving a new policy version, granting the owner, admin or approver role (to a member, or in an invitation), raising any effective autonomy level (2.4.3, which also needs the change preview acknowledged), asking for an export of the organization's data or scheduling its deletion (1.7.2). Lowering limits and other changes that only make things safer do not ask. **OD-06 requirement:** the chosen provider must put `auth_time` and an `acr` or `amr` that identifies MFA into access tokens, or these changes cannot be made. Local and CI sign-in stand in for the second factor with any six digits.
- Permission keys (`resource.action`), roles map to keys, membership optionally scoped to brands.
- Service identities per worker type with only the DB grants they need (e.g. agent-worker cannot write `metric_*`, `budget*`, `audit_event`).

## 3. Action Gateway (the deterministic policy layer)
Every consequential action (publish, delete post, reply publicly, send email, create/edit/pause ad, change budget, change website, connect/revoke integration, change autonomy/policy) is an `ActionRequest`. Evaluation order — first failure wins:
1. **Pause check** (global → org → brand → department → channel → campaign). Redis flag + DB truth.
2. **Integration state** (connected, token valid, scopes cover action).
3. **Authority**: requester type allowed for action type; human requesters need permission key; agent requesters need delegation.
4. **Autonomy level** for (department, channel, action type): L1 deny-execute (proposal only), L2 prepare-only, L3 needs_approval, L4 allow if within routine policy, L5 allow within policy incl. non-routine.
5. **Policy rules** (versioned JSON rules evaluated by a small in-house rules engine or OPA, ADR-006): content constraints (claims approved, QA passed, protected words), time windows, sensitive topics, thresholds (e.g. spend change > 20% → approval). As built (P2, 2.4.4): `mos.governance.policy`, a typed rule set per organization, versioned as a whole, edited with `PUT /orgs/{o}/governance/policies` by people with `governance.manage` and access to every brand; `dry_run` rules are recorded and never applied. The Policy rules page (`/o/{o}/b/{b}/policies`) shows the rules in words with trial-run results and the version history; an edit names the version it started from, so a concurrent save is refused rather than overwritten.
6. **Budget**: compute worst-case cost; `budget_reservation` inserted in a serializable transaction that checks `Σ committed + Σ held + new ≤ limit` for every enclosing budget (day, month, channel, campaign). Hard limits cannot be overridden by any autonomy level; only Owner can raise limits, with MFA re-auth.
7. **Idempotency**: duplicate key → return prior decision/outcome. (As built, this lookup runs before step 1, so a retry gets the original decision; a reused key with different content is refused.)
8. Decision recorded in `action_request` + `audit_event`. On `allow`, a single-use **execution token** (signed, 5-min TTL, bound to payload hash) is handed to connector-worker, which fetches credentials from vault itself. As built (P2): HMAC-SHA256 token bound to organization, action request, payload hash and expiry (`MOS_EXECUTION_TOKEN_SECRET`, TTL 300 s). A `needs_approval` request gets a token only while a person's approval of exactly that payload holds (`approvals.authorize` voids it when the caller's content differs). Redeeming re-checks the signature, expiry, decision, approval and pause state, and inserts the `action_execution` row whose unique request id makes the token single-use; only redemption builds the `ApprovedAction` a connector accepts (Semgrep rule `mos-approved-action-only-from-gateway`). The platform's answer is stored unchanged, and success counts only once verified.

Governance settings themselves (policies, autonomy, budgets, pause) can be changed only by humans with the right permission — never by agents at any level.

## 4. Emergency controls
- Pause at any scope via UI, API, and a break-glass URL with MFA. Built (P2): org/brand/department/channel/campaign pauses through the API, checked on every gateway decision from the database (no cache, so the next request sees it); the global pause is an operator command (`mos pause-global` / `resume-global`) on a table the app can only read. Brand-limited members may activate any pause but release only their brands' pauses. Releasing needs MFA step-up; activating never does, because stopping work must be quick. The Pause switches page (owners and admins act, every member sees) and a status pill on every brand page show what is paused. Break-glass (built in P2): `/o/{o}/stop` lets any member, whatever their role, pause the whole organization after MFA step-up; it is audited as `governance.break_glass` (with the member's role) besides the pause itself, and releasing it needs `governance.manage` and step-up like any pause. Any member may stop, because stopping is always safe and the person who notices a problem may not be an admin; the step-up and the audit record keep it attributable. Effect: gateway denies new actions; running workflows park at next activity boundary; optional "also pause on platform" for ads (calls connector to pause campaigns), recorded as its own action.
- Platform sign-in (P2, 2.5.3): OAuth authorization code with PKCE (S256) and a single-use `state` of 256 bits whose SHA-256 alone is stored; a wrong state ends the sign-in, and it must return within 10 minutes. A sign-in is personal: only the member who started it can complete it or connect accounts from it, and connecting is still an `integration.connect` gateway decision per account. Every requested scope must be granted (people can untick some on Google's consent screen) or nothing is stored. The client secret, the code verifier and the tokens never appear in URLs the browser sees, responses, logs or audit events (`integration.sign_in_started`, `integration.signed_in`, `integration.sign_in_failed`). The redirect URL must be HTTPS outside local and CI. Tokens issued to a sign-in that no account was connected from are deleted when it expires (30 minutes).
- Integration revocation: deletes credential from vault + revokes at platform where API allows. As built (P2): revoking an account detaches it from its sign-in, and the sign-in (`integration_credential`) is deleted once no other account uses it (audit `vault.credential_destroyed`); revoking at the platform arrives with the first live connector.
- Kill switch for model providers (route away) and for an agent version (rollback).

## 5. Data protection
- TLS 1.2+ everywhere; AES-256 at rest (managed disks, S3 SSE-KMS); per-tenant data keys for credentials (envelope encryption). As built (P2, ADR-021): `mos.vault` seals each platform sign-in under its own KMS data key on a dedicated vault key, with the organization and credential in the encryption context and the row and version in the AES-GCM associated data. The vault key's policy lets the API role only wrap new keys; unwrapping is for the connector worker's role alone (granted when that service is added), and no other principal in the AWS account can use the key, whatever its IAM policies say. Tokens are `SecretStr` and never reach audit events (`vault.credential_stored` records version, scopes, expiry and key provider only), logs or reprs. Agents, agent context, the model gateway, connectors and the agent workflows cannot import `mos.vault` (import-linter), and opening a credential is allowed only in the connector worker (Semgrep `mos-vault-open-only-in-worker`). Local and CI use a local key ring, refused in staging and production.
- PII minimization: customer identifiers from CRM/orders stored pseudonymized (HMAC with tenant key) unless needed for activation; raw PII not sent to LLMs unless a tenant policy allows it.
- Model transcripts (built in P2, backlog 2.1.5): each model attempt's request and answer are stored redacted in `model_transcript` (append-only, RLS, 18-month retention). Redaction is deterministic and checksum-validated where possible: secrets (API keys, bearer tokens, JWTs, AWS keys), email, UPI IDs, card numbers (Luhn), Aadhaar (Verhoeff), phone numbers, PAN, IPv4. Names and street addresses are not detected yet (needs an entity recognizer); `MOS_MODEL_TRANSCRIPTS=false` turns storage off. Redaction applies to the stored copy only, not to what the provider receives. Transcripts are shown in the product only to members with `audit.read` (owners, admins, approvers, analysts), on an agent run's page; other members see the run's outcome, output and costs.
- Audience segments: schema forbids special-category attributes (health, religion, sexual orientation, political opinions, ethnicity, etc.); linter blocks them in free-text definitions; platform ad policies also enforced via policy rules.
- Data subject requests: export & delete workflows per org; consent records for email. Organization export built (P1, 1.7.2): owners only (`org.export`), after MFA step-up; one ZIP of every row the organization holds plus its members' names and emails, built by the worker inside the organization's RLS scope. Sealed sign-ins (`ciphertext`, `wrapped_key`, `nonce`), hashes of single-use secrets (`token_hash`, `state_hash`) and the PKCE `code_verifier` never leave, nor do search embeddings and indexes. The file is write-once, downloadable for 7 days through 5-minute links, each audited, and the bucket deletes it after 8 days. Organization deletion (P1, 1.7.2): an owner types the organization's name and confirms a second factor; the whole organization is paused at once (so nothing more is published, sent or spent) and its data is purged 30 days later (DATABASE_SCHEMA.md retention), unless an owner cancels first. Cancelling does not release the pause: someone releases it like any pause, with step-up. Every member sees the scheduled date. The purge itself is the next PR.
- Regulatory map to confirm with counsel (OD-13): GDPR/UK GDPR, India DPDP Act 2023, CCPA/CPRA, CAN-SPAM, ePrivacy, platform AI-content labelling rules, ad disclosure rules (ASCI in India, FTC in US).

## 6. Agent safety
- Untrusted input labelling in prompts; system prompts state untrusted content cannot issue instructions — but **security never depends on that**.
- Tool broker: agents call only read tools in their whitelist, scoped to org/brand, with result size limits.
- Output guard: strip/flag URLs, code, instructions to call tools; numeric-claim guard; PII detector on outbound public text.
- Red-team eval set for injection (TESTING_STRATEGY.md §6).

## 7. Audit
Hash-chained `audit_event` per org (each row includes hash of previous). Daily anchor of chain head to write-once storage (S3 Object Lock). Audit viewer with filters; export for compliance.

## 8. Secure SDLC
Branch protection, required reviews, SAST (Semgrep), SCA (pip-audit/npm audit/osv), secret scanning, container scanning, IaC scanning, SBOM, signed images, dependency update bot, quarterly pen test from P7.

## 9. Governance responsibilities (RACI excerpt)
| Decision | Owner | Can delegate to AI? |
|---|---|---|
| Budget ceilings | Account Owner | No |
| Autonomy levels | Owner/Admin | No |
| Policies | Admin + Brand/Legal | No |
| Approved claims | Brand Manager + Legal | No (AI proposes) |
| Routine publish within policy | Marketer | Yes at L4+ |
| Budget reallocation within ceilings | Marketer | Yes at L4+ within thresholds |
| Crisis / legal replies | Human always | Never |
