# Current state

## Implementation snapshot

Source reviewed: `311d24c` (2027-01-01). This snapshot covers the classroom, policy and operator paths below. Use the [canonical capability matrix](FEATURE_MATURITY.md) for status, role checks, defaults, dependencies and source links. Neither document verifies a live deployment.

A student joins a teacher-led class with a code and display name. Open enrollment is the new-class default; teachers can restrict new seats. The [architecture map](ARCHITECTURE.md) traces ownership and permission checks. A teacher with class-create access can compile a syllabus without publishing it. Live registry import is a separate superuser action, and editing published content requires a new slug. Lesson release dates apply to a class, not to individual prerequisite progress.

Students submit work to a released material and can review or export their own portfolio. Showing an artifact to classmates requires student publication and staff moderation. A rubric response is evidence of participation, not a transcript grade. Certificate eligibility is threshold-based; issuance is a separate staff action. [Outcome semantics](OUTCOME_SEMANTICS.md) defines what the underlying events mean.

Retention presets define pruning windows; the operator must run maintenance. Student deletion of work requires confirmation from the Helper and activity stores in direct mode. Request mode instead leaves a staff action outstanding. Neither a policy setting nor a successful classroom deletion is proof that all backups have expired.

## Deployment contracts

- Google teacher SSO is shipped behind deployment flags; Microsoft and custom OIDC providers remain scaffolded.
- The domain/TLS production example defaults to `DJANGO_CSP_MODE=strict`; the general example remains report-only and the Django code fallback remains relaxed when unset.

The following notes describe the **reference topology and optional paid-compute path**, not host observations. The portal action that starts/stops a lease requires a superuser, not merely a staff session.

- Serious remote-LLM production posture is documented as: public LMS at `lms.creatempls.org`, Thundercompute vGPU private model host, helper-only server-to-server tailnet traffic, and Jetson_B running the Headscale control plane at `hs.creatempls.org`.
- Repo now ships a narrow Headscale control-plane ops bundle for the Jetson_B/`hs.creatempls.org` role: bootstrap, Compose stack, backup, restore, and systemd timer artifacts live under `ops/headscale/`.
- Helper now ships a staff-only bounded remote compute control for class sessions; provider control URLs stay server-side, the remote backend is used only when state is `ready`, and helper requests fall back to local/default mode when remote compute is off, not ready, or unavailable.
- Remote helper compute now produces durable class-scoped lease evidence: requested duration, time spent in `starting`/`ready`/`degraded`, remote route and fallback counts, leased minutes, auto-stop/manual-stop counts, recent events, and an optional approximate cost estimate when operator pricing assumptions are configured.
- Remote helper control now emits explicit bridge correlation/idempotency metadata and treats duplicate same-class activate/deactivate requests as calm bounded no-op control actions.
- `/teach/class/<id>` now surfaces a tighter remote-compute evidence slice for staff: recent lease sessions, recent events, and a simple cost-risk state alongside the existing control/export path.

## Roadmap and evidence boundaries

- The [pilot playbook](PILOT_PLAYBOOK.md) describes a proposed institutional pilot, not a verified campus deployment. [Class-local revision history and linked campus identities](DECISIONS.md#institutional-architecture-proposals-not-approved) are design options, not approved rollout work.
- The [identity plan](IDENTITY_SSO_EXPANSION_PLAN.md) is not an inventory of working identity providers. The [self-paced RFC](ASYNC_SELF_PACED_RFC.md) proposes prerequisite unlocks; do not demo automatic progression or rely on an offline upload queue.
- The [coursepack registry RFC](COURSEPACK_REGISTRY_RFC.md) and [RBAC RFC](RBAC_CAPABILITIES_RFC.md) are historical design records. Use [registry publishing](COURSEPACK_REGISTRY_PUBLISHING.md) and the [RBAC guide](RBAC_GUIDE.md) for the implemented workflows.
- The [telemetry split plan](TELEMETRY_DB_SPLIT_PLAN.md) records a prior release-cycle capture. Core reads and split writes off remain the baseline; the historical report does not verify a current cutover or restore.
- The [infrastructure roadmap](INFRASTRUCTURE_HARDENING_ROADMAP.md) distinguishes shipped lease controls and rehearsal tooling from a real blank-host Headscale restore record. The latter was not verified here. A source-release ZIP and its manifests likewise establish artifact provenance, not deployment or recovery.
- Screenshot backlog is now clear in `press/screenshots/PLACEHOLDERS.md` at the reviewed baseline. The [gallery](SCREENSHOT_GALLERY.md) illustrates workflows; screenshots are not permission or rollout tests.

For institutional evaluation, start with the [evaluator guide](START_HERE_EVALUATOR.md). For site-specific checks, use the [runbook](RUNBOOK.md) and retain results for the actual deployment.
