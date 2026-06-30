# Plan: Huckleberry ⇄ Hermes Agent (Telegram) baby-tracker bridge

## 1. Goal

Let a parent talk to **Nous Research's Hermes Agent over Telegram** in plain language and have
it both **record** and **report** baby-tracking events in the **Huckleberry** app:

- "She just had a 4 oz bottle of formula" → logs a bottle feed.
- "He slept from 1 to 3pm" → logs a completed sleep interval at those exact times.
- "Start a sleep timer" / "stop the sleep timer" → drives the live timers like the app's buttons.
- "How much has she slept today?" / "How many ounces today?" → reads history and answers.

The linked Home Assistant integration (`Woyken/huckleberry-homeassistant`) is **not** the right
vehicle for a Hermes-over-Telegram setup — it would force standing up a whole Home Assistant
server just to host one plugin. The integration is only a *consumer* of the real engine:
**`Woyken/py-huckleberry-api`**, a standalone Python client. Hermes Agent supports custom
**skills** that run shell commands, so the clean design is: a Hermes skill that calls a
purpose-built **Huckleberry CLI** which drives `py-huckleberry-api` directly. No Home Assistant.

```
You (Telegram) → Hermes Agent → SKILL.md → `hb` CLI (own venv) → py-huckleberry-api → Huckleberry (Firebase)
```

## 2. Constraints, dependencies, edge cases (discovered by reading the real code)

- **Two divergent versions of the library exist.**
  - PyPI's newest is **0.2.2**. On 0.2.2 the `log_*` methods log at *current time only* (no
    explicit timestamp), `list_*` take `int` epoch args, and `log_sleep / log_nursing /
    log_pump / log_activity / list_pump_intervals / list_activity_intervals` **do not exist**.
  - `main` is **0.4.3** (the version the HA integration pins) and has the full
    explicit-timestamp API. 0.4.3 is **not published to PyPI**.
  - Retroactive logging ("slept from 1 to 3") is core to the UX, so we target **0.4.3** and
    pin the **exact git commit** `27ec4b576748f4956fc89d6fd6f8ba9d5c7c2181` (immutable,
    reproducible).
- **0.4.3 requires Python ≥ 3.14.** Hermes Agent ships its own Python 3.11. We avoid the
  conflict by running the CLI in its **own venv** (Python 3.14, provisioned by `uv`) and having
  the skill invoke it as a subprocess. The two Pythons never mix.
- **Auth:** email + password → Firebase Identity Toolkit; tokens auto-refresh inside the lib.
  Credentials come from env vars (`HUCKLEBERRY_EMAIL`, `HUCKLEBERRY_PASSWORD`). Hermes injects a
  skill's declared `required_environment_variables` into the sandboxed exec env.
- **Timezone is mandatory** (the lib needs an IANA zone). `HUCKLEBERRY_TIMEZONE`, else auto-detect
  from `/etc/localtime`, else hard error.
- **Child selection:** `get_user().childList[*]` carries `cid` + `nickname`. Resolve by nickname
  (case-insensitive) or cid; default to the only child; error (listing options) if ambiguous.
- **Timestamps:** Firestore stores epoch seconds, but values ≥ 1e11 are milliseconds
  (per the lib's own normalization). Durations are seconds. `offset` = stored tz offset (minutes).
- **Units:** bottle/pump volumes are `ml` or `oz`; summaries normalize and report both.
  Growth is `metric` (kg/cm) or `imperial` (lbs.oz/ft.in).
- **Live timer state** has no one-shot getter; it's only exposed via Firestore snapshot
  listeners. The `status` command attaches a listener, captures the first snapshot, then detaches.
- **Edge cases handled:** ambiguous/unknown child; missing credentials; unset timezone;
  "both" diaper = wet+dirty; nursing left/right durations; pump total vs left/right; solids
  foods resolved against the curated + custom catalog, auto-creating a custom food when unknown;
  relative ("3h ago", "-90m", "1h30m ago"), clock ("9am", "13:00"), ISO, and epoch time inputs.

## 3. Existing patterns / APIs reused

- `py-huckleberry-api` 0.4.3 — full async surface (verified by introspection, not docs):
  `start/pause/resume/cancel/complete_sleep`, `log_sleep`, the nursing equivalents, `log_bottle`,
  `log_pump`, `log_solids`, `log_diaper`, `log_potty`, `log_growth`, `log_activity`,
  `list_{sleep,feed,diaper,pump,activity}_intervals`, `list_health_entries`, `get_latest_growth`,
  `get_user`, `get_child`, the solids catalog calls, and the `setup_*_listener` family.
- Pydantic models from `huckleberry_api.firebase_types` / `.models` — used as the typed contract;
  summaries discriminate the feed union by its `mode` field (`breast`/`bottle`/`solids`).
- Hermes Agent skill format — `SKILL.md` with YAML frontmatter (`required_environment_variables`,
  `metadata.hermes`), markdown sections (When to Use / Quick Reference / Procedure / Pitfalls /
  Verification), `${HERMES_SKILL_DIR}` substitution, skills live in `~/.hermes/skills/`.
- `uv` for provisioning Python 3.14 and the isolated venv (same tool the lib's README uses).

## 4. Architecture & data flow

- **`huckleberry_cli/`** (Python package, console script `hb`):
  - `timeparse.py` — `parse_instant` / `parse_range` → tz-aware datetimes.
  - `render.py` — epoch→local-ISO, duration & volume formatting, event→dict serialization.
  - `summarize.py` — aggregate typed interval lists into structured + human-readable summaries.
  - `client.py` — `HuckleberryClient`: async context manager owning the aiohttp session + API,
    child resolution, and one thin method per action/query (incl. listener-based `status`).
  - `cli.py` — argparse subcommands, async dispatch, single JSON output boundary
    (`{"ok": true|false, ...}`), exit codes.
- **`hermes-skill/huckleberry/`** — `SKILL.md` + `scripts/hb` launcher shim that execs the
  project venv's `hb`, passing the env through.
- **`install.sh`** — ensure `uv`; create `~/.huckleberry-hermes/venv` (py3.14) with the project +
  git-pinned lib; copy the skill into `~/.hermes/skills/`; print next steps.
- **`tests/`** — offline unit tests (time parsing, summaries, rendering) against the **real**
  pydantic models, plus CLI dispatch tests with an injected fake client and subprocess smoke tests.

Output contract (what the agent parses): every command prints one JSON object to stdout.
Success: `{"ok": true, "command": ..., "child": {...}, "result": {...}}`. Failure: `{"ok": false,
"error": ..., "error_type": ...}` with exit code 1.

## 5. Unknowns & risks

- **Unreleased, fast-moving library pinned to a git SHA.** Reproducible, but upstream may rename
  things in a later release; revisit the pin when 0.4.x lands on PyPI.
- **Python 3.14 requirement** for the CLI venv (handled by `uv`, but it's a real prerequisite).
- **Unofficial / reverse-engineered** Huckleberry client (Firebase). Could break if Huckleberry
  changes their backend; small inherent account risk. No official support.
- **Live end-to-end verification needs the user's real Huckleberry credentials** and a running
  Hermes Agent + Telegram bot — those secrets/services are the user's to supply, so the final
  "send a Telegram message and watch it log" step is the one thing this build cannot self-verify.
- **`status` depends on live Firestore listeners** (the only one-shot-unfriendly path); verified
  structurally, exercised for real only with live auth.
- **Hermes sandbox/backends:** the absolute-path venv launcher assumes a local/host Hermes
  deployment (the realistic home setup). Docker/remote backends would need the venv in the image.
