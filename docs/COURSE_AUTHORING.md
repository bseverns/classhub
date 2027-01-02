# Course Authoring Guide

This project loads courses directly from disk. No backend changes are required.

## Course folder structure

```
services/classhub/content/courses/<course_slug>/
  course.yaml
  lessons/
    01-lesson-slug.md
    02-lesson-slug.md
    ...
```

## Create a new course (scaffold)

```bash
python3 scripts/new_course_scaffold.py \
  --slug robotics_intro \
  --title "Robotics: Sensors + Motion" \
  --sessions 8 \
  --duration 75 \
  --age-band "5th-7th"
```

This creates:
- `course.yaml` (manifest)
- lesson markdown stubs
- a helper reference file at `services/homework_helper/tutor/reference/<slug>.md`

## Create a course from a syllabus (Markdown or DOCX)

If you have a teacher-facing session plan file in `.md` or `.docx`, you can ingest it:

```bash
python3 scripts/ingest_syllabus_md.py \
  --sessions-md /path/to/teacher_plan.md \
  --overview-md /path/to/public_syllabus.md \
  --slug scratch_game_design \
  --title "Scratch Game Design + Cutscenes Lab" \
  --default-ui-level secondary
```

Dry run (no files written):

```bash
python3 scripts/ingest_syllabus_md.py \
  --sessions-md /path/to/teacher_plan.docx \
  --overview-md /path/to/public_syllabus.docx \
  --slug scratch_game_design \
  --title "Scratch Game Design + Cutscenes Lab" \
  --default-ui-level secondary \
  --dry-run
```

Notes:
- The script supports both template-style and verbose session headers:
  - `# Session 01: Title`
  - `## Session 1: Title`
  - `Session 01: Title` (DOCX/plain)
- Use `--session-parse-mode auto|template|verbose` if you need stricter matching.
- It maps sections to lesson front matter:
  - **Mission** → `makes`
  - **Materials** → `needs`
  - **Checkpoints** → `done_looks_like`
  - **Common stuck points + fixes** → `help.quick_fixes`
  - **Extensions** → `extend`
  - **Teacher prep** → `teacher_panel.prep`
- Headings such as **Teacher prep**, **Agenda**, **Materials**, **Checkpoints**, and
  **Common stuck points + fixes** are treated as teacher-facing sections in the app.
  They are hidden on learner lesson pages and shown in teacher tools (`/teach/lessons`
  and class dashboard rows).
- DOCX works best if section titles are on their own line (e.g., “Materials”, “Agenda”).
- The script prints a warning if no session headers are found.
- Actual writes validate generated lessons. Relative Markdown links must resolve inside the generated pack; passing a teacher plan and overview does not copy adjacent source-repository assets. Bundle the referenced files into a complete coursepack, or revise the links before import. `--dry-run` prints generated text, not a validation result. `--force` permits identical content only.
- It now writes `ui_level` and `program_profile` into `course.yaml`.
  - Resolution order is:
    1. explicit metadata (`UI Level`, `Program Profile`, `Learner Level`)
    2. inferred from `Grade level` / `Age band`
    3. `--default-ui-level` (fallback `secondary`)
- Per-session overrides are supported by adding `UI Level: ...` near the top of a session body.
- `Lesson slug (for course.yaml): sNN-explicit-slug` is preserved when supplied; otherwise the slug is derived from the session number and title.
- Missing age/grade metadata stays missing; ingestion does not invent an age band.
- A `Submission` section accepts `Type:`, `Accepted:`, and `Naming:` bullets and compiles to the existing `submission` front matter.
- A `ClassHub materials` section compiles the existing material schema with pipe-delimited rows: `Checklist | Title | item; item`, `Reflection | Title | prompt`, `Rubric | Title | criterion; criterion | scale`, and `Gallery | Title | .png,.jpg | max MB`.

## Generate teacher templates (`.md` + `.docx`)

If teachers need a pre-formatted starter file, generate templates keyed by course slug:

```bash
python3 scripts/generate_authoring_templates.py \
  --slug scratch_game_design \
  --title "Scratch Game Design + Cutscenes Lab" \
  --sessions 12 \
  --duration 75 \
  --age-band "5th-7th"
```

Default output folder:

- `docs/examples/course_authoring/<slug>-teacher-plan-template.md`
- `docs/examples/course_authoring/<slug>-teacher-plan-template.docx`
- `docs/examples/course_authoring/<slug>-public-overview-template.md`
- `docs/examples/course_authoring/<slug>-public-overview-template.docx`

These files are formatted to match the ingest parser in `scripts/ingest_syllabus_md.py`
(`Session NN: Title`, `Mission`, `Teacher prep`, `Materials`, `Submission`, `ClassHub materials`, `Checkpoints`,
`Common stuck points + fixes`, `Local anchors`, `Example variants`,
`Community glossary`, `Offline handout`, `Extensions`).

Slug convention in the generated session plan:
- lesson slugs are written as `sNN-your-topic-slug` (for example `s03-loops-and-sprites`)
- keep lesson slugs lowercase with numbers and dashes only
- keep the `sNN-` prefix aligned with the session number

Teacher UI option:
- Staff users can generate the same templates from `/teach` (Teacher Portal home)
  by filling in the same four fields: slug, title, sessions, duration.
- The same card shows direct download links for any generated files for that slug.



## Change the course title after scaffolding

1) Update the course manifest:
   - `services/classhub/content/courses/<course_slug>/course.yaml`
   - Change `title: "..."`.

2) (Optional) Update lesson titles:
   - `services/classhub/content/courses/<course_slug>/lessons/*.md`
   - Edit the `title:` field in the front matter (`---` block).

No backend changes are required; the app reads these files at runtime.

## Rename a course slug (manual steps)

If you need to change the course slug after creating content, follow this order:

1) Rename the course folder:
   - `services/classhub/content/courses/<old_slug>/` → `<new_slug>/`

2) Update `course.yaml`:
   - Change `slug: <new_slug>`

3) Update lesson front matter:
   - In every lesson file, change `course: <new_slug>` (or `course_slug: <new_slug>`)

4) Update helper references (optional):
   - If you use `helper_reference: <old_slug>`, update to `<new_slug>`
   - Ensure a matching reference file exists:
     - `services/homework_helper/tutor/reference/<new_slug>.md`

5) Validate:
   - Visit `/course/<new_slug>/<lesson_slug>` and confirm the page renders.

## Lesson front matter template (recommended fields)

```yaml
---
course: <course slug>
session: 1
slug: s01-<lesson-slug>
title: <Lesson Title>
available_on: YYYY-MM-DD  # optional: intro-only until this date
duration_minutes: 75
makes: <short outcome>
needs:
  - <materials or tools>
privacy:
  - <privacy guardrails>
videos: []
submission:
  type: file
  accepted:
    - .<ext>
  naming: <example>
done_looks_like:
  - <objective check>
help:
  quick_fixes:
    - <common fix>
extend:
  - <optional stretch>
local_anchors:
  - <where students see this in the neighborhood>
  - <who uses this skill around here>
example_variants:
  - <kitchen/transit/sports/care-work/community variant>
community_glossary:
  - term: <local term>
    definition: <family-friendly explanation>
offline_handout:
  title: <optional handout title>
  subtitle: <one-line task summary>
  goal: <short outcome sentence>
  do_now:
    - <short action step>
  safety:
    - <privacy or physical-safety reminder>
  submit:
    - <what to upload or show>
  comment:
    - <peer feedback starter>
  reading_levels:
    simple:
      goal: <simpler wording for the goal>
      do_now:
        - <simpler wording for task steps>
      submit:
        - <simpler wording for the hand-in step>
    standard:
      do_now:
        - <default wording for task steps>
teacher_panel:
  purpose: <goal>
  snags:
    - <common pitfalls>
  assessment:
    - <what to look for>
---
```

Release scheduling:
- Set `available_on` in lesson front matter to keep lessons in intro-only mode until that date.
- You can also set `available_on` on each lesson entry in `course.yaml`.
- Until the date, students can open the lesson intro but cannot access full lesson sections or submit uploads.
- Staff users still see full lesson content.
- Teachers can override release dates per class from `/teach/lessons` or `/teach/class/<id>`:
  - set a date,
  - toggle hard lock,
  - open now,
  - reset back to content defaults.

To render videos on lesson pages, add `url` (or `youtube_id`) in each `videos`
entry:

```yaml
videos:
  - id: V01
    title: "Boot + desktop tour"
    minutes: 4
    outcome: "Reach desktop and identify key icons."
    url: "https://www.youtube.com/watch?v=VIDEO_ID"
```

`youtube_id` and `url` are both supported; when either resolves to YouTube, the
lesson page will embed the video and also show an external link.

Offline handout export:
- Every lesson can expose a print-friendly handout at `/course/<course_slug>/<lesson_slug>/handout`.
- PDF export is available at `/course/<course_slug>/<lesson_slug>/handout.pdf` as a simple fallback download.
- The HTML handout is the primary export surface; the current PDF path is a Latin-1 text fallback and does not preserve the full HTML handout layout. Handouts containing unsupported script characters use HTML only rather than producing a corrupted PDF.
- The handout uses `offline_handout` front matter when present and otherwise falls back to existing lesson metadata.
- Reading-level selection is deterministic and query-based: `?reading_level=simple` or `?reading_level=standard`.
- Operators can request a shipped UI language without switching their whole browser session by adding `?lang=en|es|so|ksw` to the lesson, handout, or handout PDF route. The lesson page exposes direct handout links only for content variants explicitly authored under `offline_handout.localized`.
- The syllabus ingest path preserves `Local anchors`, `Example variants`, `Community glossary`, and `Offline handout` sections from teacher-authored `.md`, `.docx`, or `.zip` sources by compiling them into lesson front matter.
- In teacher-authored source files, use bullet labels like `Goal:`, `Do now:`, `Simple goal:`, `Simple do now:`, and `Standard do now:` inside the `Offline handout` section when you want distinct simple/standard wording to survive import.
- Handout content is never machine translated at runtime. Add explicit `offline_handout.localized.<language-code>` variants in lesson YAML, or `Spanish goal:`, `Spanish do now:`, `Spanish submit:`, and `Spanish safety:` bullets in ingested source. Missing fields inside an authored variant fall back to the English/base handout; languages without an authored variant are not offered in the handout switcher.

## Static registry workflow

The coursepack SDK now supports a first real registry/index flow in addition to local ZIP builds.

Build a validated artifact, emit a checksum sidecar, and update a static registry index:

```bash
python3 scripts/coursepack_sdk.py build \
  --course-slug scratch_game_design \
  --version 20260608T120000Z \
  --source-url "https://github.com/example/classhub-curriculum/tree/main/scratch_game_design" \
  --registry-index dist/coursepacks/index.json
```

What this writes:
- the coursepack ZIP artifact,
- a sibling `.sha256` checksum file,
- a machine-readable registry index entry with:
  - `slug`
  - `version`
  - `release_channel`
  - `source_url`
  - compatibility metadata (`ui_level`, `program_profile`)
  - artifact URL/checksum/byte size metadata

Validate a registry index:

```bash
python3 scripts/coursepack_sdk.py registry-validate --index dist/coursepacks/index.json
```

List registry entries:

```bash
python3 scripts/coursepack_sdk.py registry-list --index dist/coursepacks/index.json
```

Fetch and verify an artifact from a registry index:

```bash
python3 scripts/coursepack_sdk.py registry-fetch \
  --index dist/coursepacks/index.json \
  --course-slug scratch_game_design
```

Notes:
- If `--registry-index` is set and `--artifact-url` is omitted, the SDK stores a relative artifact path from the index file to the ZIP artifact.
- If `--source-url` is omitted, the SDK records a repo-local `repo://...` source URI so the entry still has a deterministic source locator.
- Version tags remain operator-controlled. The SDK defaults to a UTC timestamp tag when `--version` is omitted, but you can also pass SemVer or other stable release labels.
- The fetch command verifies both byte size and SHA-256 before writing the downloaded copy.
- For operator publishing layout and server-side import examples, see [COURSEPACK_REGISTRY_PUBLISHING.md](COURSEPACK_REGISTRY_PUBLISHING.md).

## Homework dropbox behavior

When you run `import_coursepack`, each lesson with:

```yaml
submission:
  type: file
```

gets a `Homework dropbox` material automatically. Accepted file extensions are
taken from `submission.accepted` (or inferred from `submission.naming` if needed).
Students can open the dropbox from the lesson page and from `/student`.

## Declarative lesson materials

Coursepacks can recreate the existing checklist, reflection, rubric, and moderated-gallery materials from lesson front matter:

```yaml
materials:
  - type: checklist
    title: Pre-flight check
    items:
      - Props removed on the bench
      - Backup saved
  - type: reflection
    title: Design log
    prompt: What changed, what evidence did you collect, and what will you test next?
  - type: rubric
    title: Readiness self-check
    scale_max: 4
    criteria:
      - Safe operation
      - Evidence-based iteration
  - type: gallery
    title: Showcase artifact
    accepted: [.png, .pdf]
    max_upload_mb: 20
```

Use the existing `submission: {type: file}` field for a private homework dropbox. Use `gallery` only when student opt-in plus teacher moderation is appropriate.

## Helper configuration (optional)

- Per-course reference: set `helper_reference` in `course.yaml`.
- Per-lesson reference: set `helper_reference` in the lesson entry in `course.yaml`.
- Per-lesson allowed topics: add `helper_allowed_topics` in lesson front matter.

### STEM-tech-first reference authoring

The current helper retrieves within one scoped reference file at a time, so the order and wording inside that file matter. For STEM courses, write the reference so technology-specific grounding appears before general workflow or policy copy.

Recommended section order for course-level references:

1. `Course summary`
2. `STEM technologies in scope`
3. `Technology tags`
4. `Technology-first troubleshooting`
5. audience / environment / routines / privacy sections after that

Recommended section order for lesson-level references:

1. `Lesson summary`
2. `STEM technologies in scope`
3. `Lesson tasks`
4. `Technology-first troubleshooting`
5. submission / workflow / extension sections after that

Authoring rules:

- Name the actual student-facing tools first: `Scratch`, `Piper Computer Kit`, `breadboard`, `GPIO`, `sensors`, `.sb3`, etc.
- Include short technology tags that are likely to appear in student questions.
- Write troubleshooting as `symptom -> check -> retest`.
- Prefer one concrete block, wire path, or device check before broad study advice.
- Put privacy, submission, and classroom routine reminders later in the file unless they are the direct topic of the lesson.

Why this helps:

- The current lexical citation builder favors overlap with the student message and lesson context.
- The helper now adds a bounded STEM-tech rerank for tool-specific questions, so explicit technology sections and troubleshooting language give both the lexical fallback and local RAG path something reliable to prioritize.
- The reranker does not widen scope: it still stays inside the one signed reference file already chosen for that request.

Batch-sync helper references for all courses:

```bash
python scripts/sync_helper_references.py --dry-run
python scripts/sync_helper_references.py
```

This is the recommended server-side workflow when multiple course folders are
already present. It preserves existing hand-written course-level references and
generates only the lesson reference files that are actually routed by each
manifest by default.

Auto-generate allowed topics:

```bash
python3 scripts/add_helper_allowed_topics.py \
  --lessons-dir services/classhub/content/courses/<course_slug>/lessons \
  --write
```

## Validate video introduction order

To ensure foundational videos are introduced in sequence (`V01`, `V02`, ...):

```bash
python3 scripts/validate_lesson_video_order.py \
  --lessons-dir services/classhub/content/courses/<course_slug>/lessons
```

This reports where each video first appears and fails if a higher-numbered
video is introduced before a lower-numbered one.

Default behavior checks:
- `V01` appears in the first video-bearing session.
- `videos:` in front matter matches the `## Watch` headings in each lesson.

Strict full-course check:

```bash
python3 scripts/validate_lesson_video_order.py \
  --lessons-dir services/classhub/content/courses/<course_slug>/lessons \
  --strict-global
```

Strict mode also checks:
- Video IDs are ascending inside each lesson.
- Lower-numbered videos are introduced before higher-numbered videos.

Auto-fix Watch heading order/sync to match front matter:

```bash
python3 scripts/validate_lesson_video_order.py \
  --lessons-dir services/classhub/content/courses/<course_slug>/lessons \
  --fix-watch-sync
```

## Pre-deploy content gate

Run content checks before deployment:

```bash
python3 scripts/validate_coursepack.py --course-slug <course_slug>
```

This validates:
- `course.yaml` structure (required keys, duplicates, lesson file references)
- lesson markdown front matter presence + parseability
- manifest/front-matter slug/session consistency
- front matter `course`/`course_slug` exactly matches the course folder/manifest slug

Before promotion, record the separate human content review in
[`COURSE_PUBLICATION_REVIEWS.md`](COURSE_PUBLICATION_REVIEWS.md). Automated
validation does not replace that receipt.

Then run the full preflight:

```bash
bash scripts/content_preflight.sh <course_slug>
```

Strict global mode:

```bash
bash scripts/content_preflight.sh <course_slug> --strict-global
```

## Authoring SDK workflow (content as code)

Use the SDK wrapper when authoring locally and publishing portable artifacts:

```bash
python3 scripts/coursepack_sdk.py validate --course-slug <course_slug>
python3 scripts/coursepack_sdk.py build --course-slug <course_slug>
```

Build output defaults to:
- `dist/coursepacks/<course_slug>_<UTC timestamp>.zip`

Validate every local coursepack (useful before pushing to Git):

```bash
python3 scripts/coursepack_sdk.py validate --all
```

What SDK validation adds beyond basic manifest checks:
- `ui_level` and `program_profile` value checks in `course.yaml` and lesson metadata.
- markdown local-link integrity checks inside lesson bodies.

For roadmap and registry direction, see [COURSEPACK_REGISTRY_RFC.md](COURSEPACK_REGISTRY_RFC.md).
