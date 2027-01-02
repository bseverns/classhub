# Curriculum Operations

This guide explains how to import markdown coursepacks into the database and assign them to teachers.

## Intent

The curriculum is written in YAML/Markdown under `services/classhub/content/courses/`. To serve these to students, Class Hub imports the manifests into a structured `Class` database object. This document shows how to safely create, update, and manage those records in production.

## 1. Import or create a classroom

To turn an authored coursepack into an auditable database Class:

```bash
cd /srv/lms/app
git pull origin main
./scripts/import_coursepacks.sh
```

**Verification:**
`docker compose exec classhub_web python manage.py shell -c "from hub.models import Class; print(Class.objects.count())"` should return a number greater than 0.

### Specific imports

If you only want to import a single course (for example, `swarm_aesthetics`):

```bash
cd /srv/lms/app/compose
docker compose exec classhub_web python manage.py import_coursepack --course-slug swarm_aesthetics --create-class
```

For an installed pack, preview the exact classroom and options before applying them:

```bash
docker compose exec classhub_web python manage.py import_coursepack \
  --course-slug swarm_aesthetics --class-code CLASSCODE --replace --dry-run
```

Replace `CLASSCODE` with the target classroom's join code. The JSON lists proposed modules and materials, counts rows that replacement would remove, reports dependent student work, and counts classrooms referencing the slug (including the target). A blocking error gives a nonzero exit; warnings alone do not. The preview writes nothing and reserves nothing. Apply by removing `--dry-run`; the import checks again under lock. This flag previews an installed course, not a ZIP or registry download.

### Registry-backed imports

If your operator workflow publishes reviewed coursepack artifacts to a static registry index, you can import directly from that index instead of from a checked-out local course folder:

```bash
cd /srv/lms/app/compose
docker compose exec classhub_web python manage.py import_coursepack_registry \
  --index https://example.org/classhub-coursepacks/index.json \
  --course-slug swarm_aesthetics \
  --class-name "Swarm Aesthetics Cohort" \
  --create-class
```

Optional flags:
- `--registry-version <tag>` to pin a specific registry entry version
- `--overwrite-content` to reuse byte-identical course content already under `CONTENT_ROOT/courses/<slug>`
- `--replace` to rebuild the class's module/material layout from the imported artifact

Static registry publishing layout and examples are documented in [COURSEPACK_REGISTRY_PUBLISHING.md](COURSEPACK_REGISTRY_PUBLISHING.md).

Superuser browser alternatives:
- Teacher Portal: `/teach` → `Import Registry Coursepack`
- Admin: `/admin/hub/class/import-coursepack/`

## 2. Pushing curriculum updates

Course slugs are shared across classes. Publish changed files under a new slug rather than editing a published folder. To rebuild the module layout from an unchanged pack for an empty class:

```bash
cd /srv/lms/app/compose
docker compose exec classhub_web python manage.py import_coursepack --course-slug swarm_aesthetics --replace
```

**Boundary Note:**
`--replace` rebuilds modules and materials only when no submissions, responses (including feedback), or linked outcomes would be lost. Otherwise use a new class or append without replacement.

**Failure Mode:**
Running the command *without* `--replace` on an existing class is additive: you will end up with duplicate Sessions and Modules. 

**Recovery:**
Rebuild duplicates only before learner work exists. Afterward, leave the original class intact.

## 3. Pairing a class with a teacher

Once a Class is imported, students cannot join until a staff member takes ownership of it. If you imported the class on the command line, it starts unassigned.

1. Navigate to your server's `/admin` portal.
2. Log in using your Django Superuser or Staff credentials (OTP required).
3. Under **Hub**, click **Class staff assignments**.
4. Click **Add class staff assignment**.
5. Select the imported `Class` and the `User` (the teacher).
6. Save.

**Verification:**
When the teacher logs into `/teach`, they should now see the imported Class on their roster dashboard.
