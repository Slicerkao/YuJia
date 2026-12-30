# Private chef beta deployment

Render access is connected and Sam confirmed `秉聖's workspace`. The service
`yujia-private-beta-ilgv` is live. Docker build, application health and password
challenge are verified. Full cloud persistence, successful live-model turns and
hosted traces remain unverified; the first live user turn returned an API error.

The Dockerfile builds Next.js and installs the pinned Python requirements. One
container runs the existing loopback services plus an external password gateway.
Only `/copilot`, its v2 API, and built assets are exposed after authentication.
Legacy guest and classic routes are excluded from this chef beta.

`render.yaml` describes the smallest paid web compute plan (`0.5c-512mb`, formerly
Starter) in Oregon and a 1 GB persistent disk. Review
the provider's current charges before creating it. Configure the server secrets
in the hosting dashboard, never in source or chat:

- `DEMO_USERNAME` and `DEMO_PASSWORD` (at least 24 characters; use a password manager).
- `OPENAI_API_KEY` and an account-supported `OPENAI_MODEL`.
- Optional LangSmith key and tracing flag; tracing exports conversation content.

`DEMO_USERNAME` defaults to `chef`. Hosted startup derives `PUBLIC_ORIGIN` from
Render's documented `RENDER_EXTERNAL_URL`; an explicit HTTPS `PUBLIC_ORIGIN`
overrides it for a custom domain. The API checks this canonical origin because
Next.js receives requests on loopback behind the gateway. Only the password,
model key and supported model name require initial manual values. Configure
optional hosted tracing separately when desired; it is disabled by default.

Phone browsers use their native HTTP Basic sign-in prompt over HTTPS. This is a
single-owner beta perimeter, not multi-user authorization. Browser sign-out is
limited; rotate the password to revoke access. No credentials are embedded in URLs.

Runtime data goes to `/var/data/v2`. Startup adds only labelled synthetic fixtures
idempotently; it never copies the local kitchen. Run one instance with this SQLite
volume. Backups, retention, distributed workers and general user accounts remain
production work. `/healthz` reports application readiness without private data;
it does not prove provider/model connectivity.

Before handoff, verify the built container, unauthenticated denial, phone sign-in,
one paid synthetic model conversation, draft edits, retrieval approval, saving,
restart persistence, and hosted trace delivery if enabled. A failed model request
must remain visible rather than silently switching to mock mode.

Local gateway checks: `node --test scripts/check-hosted-gateway.cjs`.

Local verification: both gateway checks passed, 17 Python tests passed, 19 existing
TypeScript tests passed, and the production Next.js build passed. Docker is not
available on this executor, so image build/start and hosted persistence remain
unverified. Render and model access must be checked before claiming a live demo.

The real gateway -> production Next.js -> Python mock HTTP smoke also passed,
including session creation, draft constraints and saving. It uses a temporary DB
and graceful sentinel shutdown, leaving the private kitchen untouched. Run with
`YUJIA_SMOKE_PYTHON` set to the installed Python path:
`node scripts/hosted-http-smoke.cjs`.

The current Blueprint passes Render's published JSON Schema. Official Render CLI
v2.46.1 was downloaded and checksum-verified into ignored `work/tools`, but its
platform validation needs a separate CLI login. Use the connected MCP Blueprint
plan for platform-aware validation and review its concrete changes before apply.
Disable Blueprint auto-sync as well as service auto-deploy for this first beta.

### Safe model troubleshooting

Provider failures now emit allowlisted status, code, parameter and exception type,
without serializing exception messages/bodies, credentials or user input. The
same safe category is attached to failed local traces and returned as a useful
UI error (authentication, quota, rate limit, model access, schema/parameter, timeout).

For an explicitly authorized paid synthetic check, set `YUJIA_STARTUP_PROBE_ID`
to a new ASCII label. On startup it sends one short synthetic planning request,
without loading user conversations, and logs passed/failed. A persistent marker
prevents repeating that ID after restarts. Clear the setting after diagnosis;
use a new ID only to request another check. The probe does not gate readiness,
mutate chef drafts, or turn a failed model request into a rule-based conversation.
20 Python tests (including diagnostic redaction and once-only probing) passed.

### Short acceptance and trace readability (chef-v2.2)

Prompt instructions now distinguish suggested recipe quantities from invented
historical quantities. Accepting one clear recipe-drafting offer should produce
the proposal in this turn; it does not authorize saving or changing restrictions.
The response stage repeats this task boundary rather than defaulting to another
offer. The workbench shows actual before/after draft revisions, additions, edits,
removals, alternatives, rejections, retrieval queuing and the final reply. Zero
draft edits can be valid for discussion; successful execution is not a quality score.

Set `YUJIA_STARTUP_PROBE_CASE=accept-offer` with a fresh probe ID to run the paid
synthetic short-acceptance regression through the real graph in a temporary DB.
It uses synthetic history and logs only its synthetic reply/checks, never reading
real owner sessions. Its heuristic development checks need human calibration.
Clear both probe settings after verification. LangSmith cloud tracing remains
unconfigured until an owner-supplied key and explicit tracing opt-in are provided.

As checked 2026-12-29, base compute is USD 7/month and the 1 GB disk is USD
0.25/month (USD 7.25/month total before model usage, taxes and any workspace or
other usage charges). See https://render.com/pricing and review the actual plan.
