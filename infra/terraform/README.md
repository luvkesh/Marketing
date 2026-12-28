# Staging infrastructure (AWS, Terraform)

Backlog 1.1.4. Two stacks:

| Stack | Applied by | Creates |
|---|---|---|
| `bootstrap/` | a person with AWS admin access, once, from CloudShell | Terraform state bucket; GitHub OIDC provider; the `mos-staging-github-deploy` and `mos-staging-github-infra` roles GitHub Actions assumes (no AWS keys stored anywhere) |
| `staging/` | the "Apply staging infrastructure" workflow, started by a person | VPC (2 AZs, 1 NAT), Postgres 16 (RDS, encrypted, TLS-only, 7-day backups), Redis (TLS + auth), uploads bucket (KMS, private, CORS for the web origin only), ECR repositories (immutable tags, scan on push), ECS Fargate services (web, api, three worker pools, outbox relay, clamav) with Service Connect, an ACM certificate (unless you bring one), a public ALB in front of the web app only, Secrets Manager entries, CloudWatch logs, VPC flow logs |

The API is not reachable from the internet: the browser talks to the web app, and the web server calls the API inside the VPC (`http://api:8000`).

After setup, every merge to `main` deploys through `.github/workflows/deploy-staging.yml`. The workflow builds the images, stops if ECR's scan finds critical vulnerabilities, runs migrations as a one-off task, and rolls out the API and then the web app.

## Before you start
1. **AWS account**: preferably a separate account for this product. Otherwise use a separate VPC in Aertrip's account; this stack creates its own VPC, KMS keys and IAM roles, all prefixed `mos-staging`.
2. **Host name**: pick one such as `app.<your-domain>`. Terraform requests the certificate (or pass `certificate_arn` for one you already have in ap-south-1); you add its DNS validation record and a CNAME at your DNS provider.
3. **Login provider (OD-06)**: create an application in it.
   - Redirect URI: `https://<host>/auth/callback`
   - Post-logout URI: `https://<host>/`
   - Note the issuer URL and the client id.
   - Access tokens must carry the audience `mos-api`, or set `oidc_audience`.
4. **Temporal Cloud (OD-09)**: a namespace in AWS ap-south-1 with API-key authentication, and an API key for it. Note the namespace (`<name>.<account>`) and its endpoint (`ap-south-1.aws.api.temporal.io:7233`).
5. **Claude API**: a workspace-scoped key (`sk-ant-api...`) with credit, from any Claude Console account. Only the agents worker uses it, and the "Live agent evals" workflow (`.github/workflows/agent-evals.yml`), which runs `mos.cli agents-eval` on GitHub's runners and can push the results to an `evals/<run id>` branch.
6. **Bedrock**: if your account requires it, enable model access for *Cohere Embed Multilingual v3* in ap-south-1 (and Claude Opus 5.5 for the backup route).
7. **Images and video**: in the Bedrock console in **us-west-2 (Oregon)**, open the playground and run each of *Stability AI SD3.5 Large*, *Stability AI Stable Image Core* and *Luma Ray2* once, after reading its licence. That first call accepts the model's AWS Marketplace terms; the app's role is not allowed to. Staging runs with `MOS_MEDIA_PROVIDER=bedrock`.

## 1. Bootstrap (once, in AWS CloudShell)
Open CloudShell in the AWS console (region ap-south-1) and paste:
```sh
curl -fsSL https://raw.githubusercontent.com/luvkesh/Marketing/main/infra/scripts/bootstrap-cloudshell.sh | bash
```
It applies `bootstrap/` (state bucket, GitHub OIDC provider, a deploy role and an infrastructure role; no AWS keys anywhere) and prints the values for step 2. Running it again changes nothing.

## 2. GitHub environments
In the repository settings, create two environments:

| Environment | Variables | Secrets |
|---|---|---|
| `staging-infra` (add yourself as required reviewer) | `AWS_INFRA_ROLE_ARN`, `TF_STATE_BUCKET` (from step 1), `DOMAIN_NAME`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`; optional `OIDC_AUDIENCE` (default `mos-api`; WorkOS AuthKit tokens carry the client id), `SIGN_IN_PROVIDERS` (e.g. `google,apple,microsoft`: the sign-in buttons, once switched on in WorkOS), `SIGN_IN_MODE` (`hosted`, the default, or `own`: the app's own sign-in screens on the WorkOS API; needs the `WORKOS_API_KEY` secret, and in WorkOS the password reset link set to `https://<domain>/sign-in/reset`), `CERTIFICATE_ARN`, `AWS_REGION` | `TEMPORAL_API_KEY` |
| `staging` | `AWS_DEPLOY_ROLE_ARN` (from step 1), `STAGING_URL` = `https://<host>`; optional `AWS_REGION` | none |

The Claude API key is a **repository** secret, `ANTHROPIC_API_KEY` (Settings, Secrets and variables, Actions, Repository secrets), because the "Live agent evals" workflow uses it too.

Optional secrets for the AI search check (repository or `staging-infra` secrets): `OPENAI_API_KEY`, `GEMINI_API_KEY` (paid tier), `PERPLEXITY_API_KEY`, `DEEPSEEK_API_KEY`. Claude is asked with `ANTHROPIC_API_KEY` (web search must be on for the organization in the Claude Console). Each one that is set is stored in Secrets Manager and given to the API and the connectors worker; one that is missing leaves that assistant "not connected yet". After adding or changing one, run **Apply staging infrastructure** (`step=apply`) so the services pick it up.

Platform sign-in on Connected accounts (optional; each missing provider leaves its tiles on "Coming soon"). Each needs a client you register once with the provider, with the redirect URL `https://<DOMAIN_NAME>/integrations/callback` written exactly so:

| Provider | `staging-infra` variables | `staging-infra` secrets | Opens |
| --- | --- | --- | --- |
| Google (Google Cloud console, APIs & Services: OAuth consent screen, then Credentials, OAuth client ID, type Web application; enable the Google Analytics Admin, Google Analytics Data, Search Console and Google Ads APIs) | `GOOGLE_OAUTH_CLIENT_ID`; `GOOGLE_ADS_ENABLED=true` once the project has Google Ads API Explorer access | `GOOGLE_OAUTH_CLIENT_SECRET` | Google Analytics 4, Google Search Console, Google Ads |
| Meta (developers.facebook.com: a Business app with Facebook Login for Business; Valid OAuth Redirect URIs) | `META_APP_ID`; optional `META_LOGIN_CONFIG_ID` | `META_APP_SECRET` | Facebook Pages, Instagram |

Until Google verifies the consent screen (sensitive scopes) only its test users can sign in; until Meta grants Advanced Access after app review only people with a role on the app can. Then run **Apply staging infrastructure** (`step=apply`).

## 3. Infrastructure
Run the **Apply staging infrastructure** workflow (Actions tab) three times:
1. `step=certificate`: requests the certificate and lists the DNS record to add. Add it.
2. `step=plan`: shows what will be created (about 150 resources).
3. `step=apply`: creates everything (about 30 minutes; it waits for the certificate). The summary shows the load balancer's address: point a CNAME for your host at it.

To run Terraform by hand instead: `cp backend.hcl.example backend.hcl`, `cp terraform.tfvars.example terraform.tfvars`, set `TF_VAR_temporal_api_key` and `TF_VAR_anthropic_api_key`, then `terraform init -backend-config=backend.hcl && terraform apply`.

The services start before any image exists. Their tasks keep failing until the first deploy pushes images; that is expected.

## 4. Deploy
Run the **Deploy staging** workflow once by hand, or merge to `main`. It builds the images, stops on critical vulnerabilities, migrates the database and creates every database login role and the Temporal schedules, then rolls out the API, the workers and the relay, then the web app.

## Moving to a new address
The web app's address is one setting, `DOMAIN_NAME`. Everything that names the address follows it: the certificate, `MOS_WEB_URL`, the sign-in and connected-account return addresses, the unsubscribe and pay page addresses, and the addresses the upload and video buckets accept. To move:
1. Add the new redirect addresses at every sign-in provider first (WorkOS `https://<new>/auth/callback`; Google and Meta `https://<new>/integrations/callback`), keeping the old ones.
2. Set `DOMAIN_NAME` to the new host and `PREVIOUS_DOMAIN_NAMES` to a JSON list of the old ones, e.g. `["marketing.example.com"]`. The certificate then covers both and the load balancer redirects (301) every request for an old host to the same path at the new one.
3. Run `step=certificate`, add the new validation record to the new host's DNS (the old host's record stays as it is), then `step=apply` and a deploy. Point a CNAME for the new host at the load balancer. Change `STAGING_URL` in `staging`.
4. When the old host is no longer needed: set `PREVIOUS_DOMAIN_NAMES` to `[]`, apply, delete the old DNS records and remove the old redirect addresses at the providers. Everyone signs in again once, because a sign-in belongs to one address.

## Running costs (sizes chosen 2026-12-28, before launch)
- Tasks run on Graviton (`CPU_ARCHITECTURE`, a repository variable read by both workflows; default `ARM64`, or `X86_64`). ClamAV stays x86 (its official image has no ARM build).
- One API copy (`api_desired_count = 1`); set 2 again before launch.
- Worker pools and the relay on Fargate Spot (`workers_on_spot`); Temporal retries work when AWS takes a task back.
- All app secrets are keys of one Secrets Manager secret, `mos-staging/app`.
- Container Insights off (`container_insights`).
- Database `db.t4g.small` (changes apply at once, 5-10 minutes down; run the apply with `snapshot` ticked first).
- A `t4g.micro` NAT instance instead of a NAT gateway (`nat_instance_type`, network.tf). If it fails, EC2 recovers it; outgoing calls pause until then.
- **Changing any of these: run `step=apply`, then Deploy staging straight away.** Services keep the task definitions the last deploy registered (`ignore_changes`); a worker service that Terraform re-creates, or a task started from an older definition after the secrets moved, fails until the deploy registers new ones.

## What runs
| Service | Command | Notes |
|---|---|---|
| `web` | Next.js | the only public service, behind the ALB |
| `api` | uvicorn | inside the VPC only; platform admin login `mos_platform_user` |
| `orchestration` | `mos.cli worker --pool orchestration` | also the purge and audit-check logins |
| `connectors` | `mos.cli worker --pool connectors` | own task role, the only one that can open stored sign-ins |
| `agents` | `mos.cli worker --pool agents` | Claude API key; `MOS_MODEL_GATEWAY=anthropic` |
| `relay` | `mos.cli outbox-relay` | `mos_relay_user` login |
| `clamav` | clamd | upload scanning |

## Notes
- **Platform sign-ins**: a second KMS key, `alias/mos-staging-vault`, wraps the data key of each stored integration credential (ADR-021). Its key policy lets the account manage it but not use it; the API role may only wrap new data keys, and only the connector worker's role (`mos-staging-connectors`) may unwrap them. Deleting the key makes every stored sign-in unreadable, so it has a 30-day deletion window.
- **Secrets**: passwords are generated by Terraform and stored in Secrets Manager, encrypted with the stack's KMS key. Terraform state therefore contains them, so the state bucket is private, encrypted, versioned and TLS-only.
- **Provider lock file**: commit `staging/.terraform.lock.hcl` and `bootstrap/.terraform.lock.hcl` after the first real `init`. Add other platforms with `terraform providers lock -platform=darwin_arm64 -platform=linux_amd64`.
- **Approximate staging cost**, on-demand in ap-south-1: about USD 220–260 per month, plus Temporal Cloud usage.
  - NAT gateway: about 35
  - ALB: about 20
  - RDS db.t4g.medium: about 60
  - Redis cache.t4g.micro: about 12
  - Fargate web + api: about 30
  - Fargate workers (3) + relay: about 40
  - Fargate clamav (4 GB): about 45
  - Logs and storage: the rest
- **Not yet**:
  - WAF on the ALB
  - ALB access logs
  - Multi-AZ database and NAT (production)
  - The ClamAV image mirrored into ECR
  - The ADOT collector sidecar for traces (`MOS_OTEL_EXPORTER_OTLP_ENDPOINT`)
  - Production stack
