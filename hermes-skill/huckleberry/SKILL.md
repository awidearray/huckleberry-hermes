---
name: huckleberry
description: Log and read baby data in Huckleberry via the hb CLI
version: 1.0.0
author: Logan
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    tags: [Baby, Tracking, Huckleberry, Parenting]
    requires_tools: [terminal]
required_environment_variables:
  - name: HUCKLEBERRY_EMAIL
    prompt: "Huckleberry account email"
    help: "The email you log into the Huckleberry app with."
    required_for: "authenticating to Huckleberry"
  - name: HUCKLEBERRY_PASSWORD
    prompt: "Huckleberry account password"
    help: "The password for your Huckleberry app account."
    required_for: "authenticating to Huckleberry"
  - name: HUCKLEBERRY_TIMEZONE
    prompt: "Your IANA timezone (e.g. America/Los_Angeles)"
    help: "Used to interpret times like '9am' and to bucket 'today'. Auto-detected if blank."
    required_for: "interpreting times correctly"
---

# Huckleberry Baby Tracker

Log and query a baby's sleep, feeds, diapers, pumping, growth, and activities in the
Huckleberry app on the user's behalf, using the `hb` command-line tool.

## When to Use

Use this skill whenever the user reports or asks about baby care, e.g.:

- "She just had a 4 oz bottle of formula" → log a bottle.
- "He slept from 1 to 3pm" / "she napped 45 minutes" → log a completed sleep.
- "Start/stop the sleep timer" → drive the live timer.
- "Changed a wet diaper" → log a diaper.
- "He went pee on the potty" → log a potty event (not a diaper).
- "Gave her Tylenol" / "her temp was 100.4" → these are recorded in Huckleberry's health
  section; you can *read* them back (`health-log`) but the library has no API to log them.
- "How much did she sleep today?" / "how many ounces so far?" / "did she have a fever today?"
  → read and summarize.

If the user has more than one child, figure out which child they mean and pass
`--child "<name>"`; if it's unclear, ask.

## Quick Reference

Run the CLI with: `${HERMES_SKILL_DIR}/scripts/hb <command> [flags]`. Every call prints **one
JSON object**; parse it. Success is `{"ok": true, ...}`, failure is `{"ok": false, "error": ...}`.

| Intent | Command |
| --- | --- |
| Who/what children | `hb children` · `hb whoami` |
| Current live timers | `hb status` |
| Day summary | `hb summary --range today` |
| Sleep/feed/diaper history | `hb sleep-log --range today` (also `feed-log`, `diaper-log`, `pump-log`, `activity-log`) |
| Health history (temp/meds) | `hb health-log --range today` |
| Latest growth | `hb growth-latest` |
| Solids food catalog | `hb foods-curated` · `hb foods-custom [--include-archived]` · `hb add-food --name "Avocado"` |
| Live sleep timer | `hb sleep start|pause|resume|cancel|complete` |
| Live nursing timer | `hb nursing start|pause|resume|switch|cancel|complete [--side left|right]` |
| Log past sleep | `hb log-sleep --start "13:00" --end "15:00"` |
| Log past nursing | `hb log-nursing --start "1pm" --end "1:20pm" --side left --left-min 12 --right-min 8` |
| Log bottle | `hb log-bottle --amount 120 --type Formula --units ml --at "30m ago"` |
| Log pumping | `hb log-pump --total 90 --minutes 15 --units ml --at now` |
| Log solids | `hb log-solids --foods "banana,oatmeal" --reaction LOVED --at now` |
| Log diaper | `hb log-diaper --mode both --pee medium --poo big --color yellow --at now` |
| Log potty | `hb log-potty --mode pee --how wentPotty --at now` |
| Log growth | `hb log-growth --weight 5.2 --units metric --at now` |
| Log activity | `hb log-activity --mode tummyTime --minutes 20 --start now` |

**Time flags** (`--at`, `--start`, `--end`) accept: `now`, `3h ago`, `-90m`, `1h30m ago`,
`in 20m`, `9:30am`, `13:00`, an ISO timestamp (`2026-06-30T13:00`), or a unix epoch.

**Choices:** bottle `--type` ∈ {Breast Milk, Formula, Tube Feeding, Cow Milk, Goat Milk, Soy Milk,
Other}; `--units` ∈ {ml, oz}; diaper/potty `--mode` ∈ {pee, poo, both, dry}; potty `--how` ∈
{satButDry, wentPotty, accident}; amounts ∈ {little, medium, big}; `--color` ∈ {yellow, brown,
black, green, red, gray}; `--consistency` ∈ {solid, loose, runny, mucousy, hard, pebbles, diarrhea};
solids `--reaction` ∈ {LOVED, MEH, HATED, ALLERGIC}; growth `--units` ∈ {metric, imperial}; activity
`--mode` ∈ {bath, tummyTime, storyTime, screenTime, skinToSkin, outdoorPlay, indoorPlay, brushTeeth}.

## Procedure

1. **Translate the user's words into one command.** Pick the command from the table. Convert any
   stated time into a `--at/--start/--end` value — prefer the user's phrasing (`"45m ago"`,
   `"2pm"`); you know the current time, so compute relative offsets when needed.
2. **Run it:** `${HERMES_SKILL_DIR}/scripts/hb <command> [flags]`.
3. **Read the JSON.** On `ok: true`, confirm back to the user in plain language using the
   `result` (for `summary`, the `result.headline` is a ready-made one-liner). On `ok: false`,
   tell the user what failed using `error` (e.g. wrong credentials, ambiguous child).
4. **For questions** ("how much…"), use `summary` for totals or a `*-log` command for the list,
   then answer conversationally — don't dump raw JSON at the user.
5. **Confirm before bulk or destructive actions** (e.g. `nursing cancel`, `sleep cancel` discard
   an in-progress timer without saving).

## Pitfalls

- **Live timer vs. completed entry.** `hb sleep start` begins a running timer (like tapping the
  app). To record a nap that already finished, use `hb log-sleep --start … --end …`. Don't start a
  timer when the user is reporting something in the past.
- **`both` diaper** means wet *and* dirty — use `--mode both`, not two calls.
- **Potty vs. diaper.** If the child used a potty/toilet, use `hb log-potty` (it has `--how`
  satButDry|wentPotty|accident), not `hb log-diaper`.
- **Temperature/medication are read-only.** You can answer "did she have a fever?" via
  `hb health-log`, but there's no command to log a temperature or medication.
- **Units matter.** Ask or infer ml vs oz; the user saying "four ounces" → `--amount 4 --units oz`.
- **Multiple children.** If `hb children` shows more than one, every child-scoped command needs
  `--child "<name>"` or it returns an "ambiguous child" error.
- **`cancel` discards.** `sleep cancel` / `nursing cancel` throw away the in-progress timer; use
  `complete` to save it.
- **Quoting.** Quote any flag value with spaces, e.g. `--type "Breast Milk"`, `--start "1:00 pm"`.

## Verification

The skill is wired up correctly when this prints `{"ok": true, ...}`:

```bash
${HERMES_SKILL_DIR}/scripts/hb children
```

And a real read works:

```bash
${HERMES_SKILL_DIR}/scripts/hb summary --range today --pretty
```

If you get `{"ok": false, "error_type": "ConfigError"}`, the credentials or timezone env vars
aren't set; if "hb CLI not installed", run `install.sh` from the huckleberry-hermes repo first.
