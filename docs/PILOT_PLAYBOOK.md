# Pilot Playbook (18-student run)

## Summary
This page is the “how we ran it” guide for a small pilot (≈18 students) of ClassHub.

It exists to:
- keep the operator calm
- keep the teacher unblocked
- keep student data minimal and deletable
- generate a shareable story others can replicate

If you are deploying for the first time, do [DAY1_DEPLOY_CHECKLIST.md](DAY1_DEPLOY_CHECKLIST.md) first.
If you are teaching tomorrow, do [NON_DEVELOPER_GUIDE.md](NON_DEVELOPER_GUIDE.md) + [TEACHER_PORTAL.md](TEACHER_PORTAL.md).

## What to do now
1. Copy the “Pilot config profile” section into `compose/.env` as deltas (do not overwrite secrets).
2. Run a full dry run with `bash scripts/system_doctor.sh --smoke-mode strict`.
3. Teach one “empty-room rehearsal” class: join → lesson → helper → upload → `/student/my-data` delete/end-session.
4. Decide the retention window for this pilot and enable the retention timer after you are comfortable.

## Verification signal
On class day, you can answer “are we healthy?” in under 60 seconds:
- `/healthz` returns 200
- `/helper/healthz` returns 200
- smoke check passes: join + helper chat + teacher portal

---

## Pilot framing: what this run is (and isn’t)

### Goals
- Run a classroom loop with low friction:
  - join by class code
  - lesson delivery
  - submissions
  - optional helper hints
- Practice “kid gloves + armor”:
  - explicit data controls (`/student/my-data`)
  - no ad-tech posture
  - safe downloads
  - minimal event payloads
- Build a replicable playbook for other teachers/operators.

### Non-goals (for this pilot)
- No remote LLM backend.
- No large-scale roster/account systems for students.
- No complex analytics beyond operational safety logs.
- No “perfect” retention automation on day 1 (we phase it in).

---

## Pilot config profile (recommended defaults)

These are deltas for `compose/.env`. Keep your secrets and host values intact.

```dotenv
# Keep the site usable under classroom conditions.
CLASSHUB_SITE_MODE=normal

# Cohort profile baseline (use elementary for younger learners).
CLASSHUB_PROGRAM_PROFILE=secondary

# Student privacy posture (pilot-safe defaults).
CLASSHUB_PORTFOLIO_FILENAME_MODE=generic
CLASSHUB_STUDENT_EVENT_IP_MODE=truncate
CLASSHUB_STUDENT_EVENT_RETENTION_DAYS=180
CLASSHUB_SUBMISSION_RETENTION_DAYS=90

# Keep uploads within expected classroom reality.
CLASSHUB_UPLOAD_MAX_MB=200
CADDY_CLASSHUB_MAX_BODY=220MB

# Helper stays local for this pilot.
HELPER_LLM_BACKEND=ollama
HELPER_REMOTE_MODE_ACKNOWLEDGED=0
HELPER_STRICTNESS=light
HELPER_SCOPE_MODE=strict
HELPER_TOPIC_FILTER_MODE=strict
HELPER_MAX_CONCURRENCY=2
HELPER_INTERNAL_RESET_EXPORT_BEFORE_DELETE=0
HELPER_CLASS_RESET_ARCHIVE_ENABLED=0
HELPER_CLASS_RESET_ARCHIVE_DIR=/uploads/helper_reset_exports

# Join rate limit (protect against accidental hammering / refresh storms).
CLASSHUB_JOIN_RATE_LIMIT_PER_MINUTE=20
# Optional explicit lock-in (secure default is enabled for every profile):
# CLASSHUB_REQUIRE_RETURN_CODE_FOR_REJOIN=1

# Retention maintenance script defaults (safe starting point).
RETENTION_SUBMISSION_DAYS=90
RETENTION_EVENT_DAYS=180
RETENTION_HELPER_EXPORT_DAYS=30
RETENTION_SCAVENGE_MODE=report

# Optional CSP canary before full strict flip:
# DJANGO_CSP_MODE=strict
# DJANGO_CSP_POLICY=default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; img-src 'self' data: https:; media-src 'self' https:; frame-src 'self' https://www.youtube-nocookie.com; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self' https:;
```

Profile map and overrides: [PROGRAM_PROFILES.md](PROGRAM_PROFILES.md)

Research note:
- Keep helper reset archives disabled for the recommended pilot.
- Enable them only after a dated notice, archive-specific participant choice, contact, retention period, and named custodian are in active use.
- Access to any approved export must remain limited to class teachers and approved administrators.

## Choosing the setting

**Community workshop:** use the original classroom loop above. A return code gets a learner back to work in that class without collecting a school identity. **Multisite program:** reuse the coursepack, not the roster. Assign classes and staff to the intended organizations; rehearse that a staff member can see their own class and cannot see a neighboring site’s submissions or exports. Organization roles do not establish a site’s staffing, incident coverage or capacity. **Higher education:** use ClassHub as a studio companion when learners can participate without a campus account. Keep the campus LMS and registrar authoritative for enrollment and grades. If the department needs the items marked development as launch requirements, do not pilot on that basis.

### Institutional fit and gaps

**Existing** = implemented, not field acceptance; **configuration** = local setup; **integration** = campus-side connection or mapping; **development** = missing product behavior; **policy** = institutional decision; **unknown** = evidence the host must obtain. Code anchors starting `hub/` are under `services/classhub/`.

| Need | What works now; what still belongs elsewhere |
| --- | --- |
| Persistent identity and institutional authentication | **Existing/configuration:** `hub/services/student_join.py` returns a student to the same class. Google staff OIDC can be configured for pre-provisioned users. **Integration:** campus IT owns IdP registration and outage rehearsal. **Development/policy:** student SSO, managed cross-class identity, Microsoft/custom callbacks; see [provider status](IDENTITY_SSO_EXPANSION_PLAN.md#what-can-be-enabled-today). |
| Academic terms | **Existing:** `Class` is a roster; `keep_for_semester` is a retention preset, not an academic calendar. **Configuration/policy:** name and close one class manually per offering. **Development:** modeled terms, rollover and effective dates. |
| SIS enrollment sync | **Existing:** `Class.enrollment_mode` and `ClassInviteLink` control joins. **Integration + development:** no evidenced SIS reconciliation for adds, drops or reenrollment. A registrar-owned roster and instructor’s manual check suffice only in this voluntary pilot. |
| Co-teaching and departmental administration | **Existing/configuration:** multiple `ClassStaffAssignment` rows per class, `OrganizationMembership`, custom roles and `ClassStaffModuleScopeGrant` support scoped staff work. Assignment alone is not proof of least privilege: test actual reads, writes and exports per role. **Policy:** designate lead and substitute. **Development** for nested departments or registrar delegation beyond the flat organization/class model. |
| Cross-listing | **Existing:** `Module.classroom` binds materials to one roster. Reuse a coursepack in separate sections without joining their rosters. **Development/integration:** shared teaching space with independent section membership, drops and reporting. Do not pool join codes as a substitute. |
| Revision history | **Existing:** `ClassLessonOverride` is current text; reset returns to source. Multiple `Submission` uploads and remix attribution are not a reviewed draft chain. **Development:** class-local history/restore and attempt-specific review; see [revision alternatives](DECISIONS.md#proposal-retain-the-exact-class-lesson-a-teacher-revised). |
| Formal assessment and grade export | **Existing:** `StudentMaterialResponse` holds learner rubric scores/reflection; `hub/services/teacher_roster_class_exports_outcomes.py` exports sessions, artifacts, milestones and certificate status. These are not instructor-awarded grades. **Development + integration + policy:** authoritative marks, revisions/appeals and mapped, reconciled grade passback; use the campus LMS for all grading. |
| Longitudinal portfolios | **Existing:** `student_portfolio_export` in `hub/views/student.py` requires the current student and class; learners can retain their own ZIPs. **Development/policy:** hosted cross-term portfolios need explicit identity links, controlled visibility, portability and expiry. Do not join exports by pseudonym. |
| Accessibility | **Existing:** `scripts/a11y/run_smoke.mjs` checks selected flows. **Policy/unknown:** campus accessibility lead must check the actual lesson, media, keyboard and assistive-technology journey, agree on an equivalent alternative, and record blockers; a smoke pass is not a conformance finding. |
| Records retention | **Existing/configuration:** class presets, `/student/my-data`, `scripts/retention_maintenance.sh` and its dry run. **Policy/unknown:** records officer sets applicable schedules, holds, export custody and backup expiry. Automated pruning is not hold enforcement; exclude records requiring a hold the operator cannot honor. |
| Operational ownership | **Existing:** [runbook](RUNBOOK.md), `scripts/system_doctor.sh` and `scripts/backup_restore_rehearsal.sh`. **Policy/unknown:** every site must name a primary, backup, support hours and incident contact and show an actual restore/handoff. Scripts alone are not coverage or a service-level agreement. |

## Higher-ed studio pilot (proposed)

**Question:** Can one instructor run an optional, ungraded studio exercise and return work to learners without a second institutional record system? Limit the trial to one department, one section, up to 18 volunteers and two sessions within two weeks. Use a private dropbox, pseudonyms and return codes. No real SIS feed, grades, linked identities, cross-list, publication, research archive or remote helper. Offer the same exercise via the campus LMS with no penalty. This is a proposed trial, not a report of a completed higher-ed deployment.

| When | Owner and required action |
| --- | --- |
| Before invitations | Department sponsor records dates, named instructor, operator and backup, accessibility contact and records/privacy owner. Records owner signs off on notice, permitted artifacts, deletion schedule (including copies/backups) and whom to contact. Instructor confirms participation/withdrawal outside ClassHub; do not upload the registrar roster. No agreement or coverage means no launch. |
| Empty-room rehearsal | Instructor and operator use synthetic learners to join, rejoin, upload, review, export, withdraw access and exercise deletion. Test a second class is denied the first class’s work. Accessibility lead checks keyboard and screen-reader use on that lesson, including upload errors and export. Backup operator demonstrates restore to an isolated target; record result, not learner data. |
| Each session | Instructor offers both routes and records aggregate attempts/successes for join/rejoin, upload and export, plus help requests; operator records minutes of intervention and incidents. Never use activity counts as attendance, mastery or grades. |
| Stop | Instructor moves the activity to the campus LMS immediately for wrong-person access, unexpected disclosure, lost work, an inaccessible required step without an equivalent route, missed withdrawal, or unavailable operator/backup. Operator suspends admissions and affected access, notifies contacts and follows incident/records instructions; do not erase evidence during review. Sponsor must approve any restart. |
| Exit after session two or stop | Instructor offers each participant private export and verifies a sample ZIP opens with synthetic work. Operator closes joins, revokes pilot access, checks exports/backups against the agreed schedule and records disposal or a dated follow-up owner. Records owner confirms disposition. Keep only approved aggregate results and incident references outside the classroom. |

**Decision at exit:** sponsor and instructor compare attempted vs completed loops, time spent supporting each session and anonymous learner feedback against the campus LMS alternative. Recommend another bounded trial only if all willing participants had a working route, there are no unresolved access, accessibility or records incidents, the backup can operate the service, and the department accepts the measured support cost. Otherwise stop or fix the specific blocker and repeat the rehearsal. A successful studio trial does not authorize broader deployment or either [architecture proposal](DECISIONS.md#institutional-architecture-proposals-not-approved).
