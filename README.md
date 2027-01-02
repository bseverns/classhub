# Class Hub
[![test-suite](https://github.com/bseverns/ClassHub/actions/workflows/test-suite.yml/badge.svg)](https://github.com/bseverns/ClassHub/actions/workflows/test-suite.yml)
[![security](https://github.com/bseverns/ClassHub/actions/workflows/security.yml/badge.svg)](https://github.com/bseverns/ClassHub/actions/workflows/security.yml)
[![docs](https://github.com/bseverns/ClassHub/actions/workflows/docs.yml/badge.svg)](https://github.com/bseverns/ClassHub/actions/workflows/docs.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Class Hub is classroom-first, self-hosted learning infrastructure built for reliable operations, inspectable behavior, and privacy-forward defaults.

The repo’s current infrastructure claim is narrow on purpose: ClassHub treats AI as leased infrastructure rather than ambient platform logic, so the public classroom experience can stay calm while private compute remains bounded, accountable, and replaceable.

## Front-door map

Use these four docs as the canonical entrypoints, each with one job:

- `README.md` (this file): repository front door and quick operator/developer start.
- [`docs/START_HERE.md`](docs/START_HERE.md): role-based docs router.
- [`docs/PUBLIC_OVERVIEW.md`](docs/PUBLIC_OVERVIEW.md): external evaluator/funder overview.
- [`docs/CURRENT_STATE.md`](docs/CURRENT_STATE.md): current implementation summary. For defaults and opt-in capabilities, use the [capability matrix](docs/FEATURE_MATURITY.md).

## What it is

- Cohort-based learning container.
- Organization-scoped access boundaries.
- Class-code enrollment by default; instructors can restrict new joins or use seat-limited invitations.
- Outcome tracking and export.
- Certificate eligibility and issuance.

## What it is not

- Not a marketing website.
- Not a payment processor.
- Not a CRM.
- Not a behavioral analytics system.
- Not a surveillance-based LMS.

## Architecture at a glance

- `Class Hub` (Django): student join/session flows, class views, `/teach`, `/admin`.
- `Homework Helper` (Django): separate tutor service under `/helper/*`.
- Homework Helper is the only runtime component that crosses the private compute boundary.
- `Caddy`: reverse proxy and TLS termination.
- `Postgres`: primary data store.
- `Redis`: cache/rate-limit/queue state.
- `MinIO`: optional backup/ops component.

Detailed architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

```mermaid
flowchart LR
  You["Browser or operator terminal"]
  Edge["Public LMS edge<br/>lms.creatempls.org"]
  Hub["Class Hub app"]
  Helper["Homework Helper app (/helper/*)"]
  Data["Postgres + Redis + uploads"]
  Model["Private model host<br/>tailnet-only"]
  Control["Jetson_B / Headscale<br/>control plane only"]

  You --> Edge
  Edge --> Hub
  Edge --> Helper
  Hub --> Data
  Helper --> Data
  Helper --> Model
  Control -. coordinates LMS/model tailnet nodes .- Helper
  Control -. control plane only .- Model
```

## Quickstart (local)

```bash
bash scripts/quickstart_stack.sh --yes --mode local --with-admin \
  --admin-username admin --admin-email admin@example.org
```

The wrapper generates and prints a one-time admin password when none is supplied, rejects placeholder passwords, and provisions the first admin authenticator plus a backup token.

Then open:

- Student join: `http://localhost/`
- Teacher login: `http://localhost/teach/login` (or `http://localhost/admin/login/` for admin console access)

The quickstart and deploy scripts now default to a bundled CPU-local helper smoke path via Ollama. That local path is intentionally small and bounded so operators can validate the LMS stack on modest hardware without turning the LMS host into the serious production inference node. If you later move the helper to a private remote model host, the serious production path is a public LMS plus a private tailnet-only model endpoint that only Homework Helper can reach. For the current createMPLS deployment, Jetson_B primarily runs Headscale at `hs.creatempls.org` while the class LLM lives on a Thundercompute vGPU tailnet endpoint. The ClassHub runtime remains provider-neutral (`LLM_BACKEND`, `LLM_BASE_URL`, `LLM_API_KEY`).

## Production posture (important)

- Domain/TLS deployments should start from `compose/.env.example.domain`.
- Production default is strict org boundary: `REQUIRE_ORG_MEMBERSHIP_FOR_STAFF=1`.
- Local/dev and migration scenarios may temporarily use `REQUIRE_ORG_MEMBERSHIP_FOR_STAFF=0`.
- Serious private-LLM production path: keep `lms.creatempls.org` public, keep the Thundercompute vGPU model host private, and route only Homework Helper server-to-server traffic over the tailnet.
- For the current createMPLS deployment, Jetson_B runs the Headscale control plane at `hs.creatempls.org`; the ClassHub runtime itself stays control-plane-agnostic and uses `LLM_BASE_URL` + `LLM_API_KEY`.

## Next docs

- Local demo and first run: [`docs/TRY_IT_LOCAL.md`](docs/TRY_IT_LOCAL.md)
- Security baseline: [`docs/SECURITY.md`](docs/SECURITY.md)
- Day-1 deployment checklist: [`docs/DAY1_DEPLOY_CHECKLIST.md`](docs/DAY1_DEPLOY_CHECKLIST.md)
- Runbook and operations: [`docs/RUNBOOK.md`](docs/RUNBOOK.md)
- Private LLM topology: [`docs/PRIVATE_LLM_BACKEND.md`](docs/PRIVATE_LLM_BACKEND.md)
- Headscale operator guide: [`docs/HEADSCALE_CONTROL_PLANE.md`](docs/HEADSCALE_CONTROL_PLANE.md)
- Jetson_B Headscale role: [`docs/JETSON_B_HEADSCALE_ROLE.md`](docs/JETSON_B_HEADSCALE_ROLE.md)
- Remote compute lease control: [`docs/REMOTE_HELPER_COMPUTE_CONTROL.md`](docs/REMOTE_HELPER_COMPUTE_CONTROL.md)
- Remote compute evidence: [`docs/EVIDENCE_REMOTE_COMPUTE.md`](docs/EVIDENCE_REMOTE_COMPUTE.md)
- Infrastructure hardening roadmap: [`docs/INFRASTRUCTURE_HARDENING_ROADMAP.md`](docs/INFRASTRUCTURE_HARDENING_ROADMAP.md)
- Feature flags and maturity: [`docs/FEATURE_MATURITY.md`](docs/FEATURE_MATURITY.md)

## Repository links

- Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)
- Service docs: [`services/classhub/README.md`](services/classhub/README.md), [`services/homework_helper/README.md`](services/homework_helper/README.md)
- Press kit: [`press/README.md`](press/README.md)
