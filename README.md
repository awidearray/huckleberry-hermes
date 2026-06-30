# Huckleberry ⇄ Hermes Agent (Telegram)

Talk to **Nous Research's [Hermes Agent](https://hermes-agent.nousresearch.com) over Telegram**
in plain language and have it log and report your baby's sleep, feeds, diapers, pumping, growth,
and activities in the **[Huckleberry](https://huckleberrycare.com)** app.

```
You (Telegram) → Hermes Agent → SKILL.md → `hb` CLI (own venv) → py-huckleberry-api → Huckleberry
```

> *"She had a 4 oz bottle of formula"* → logs a bottle.
> *"He slept from 1 to 3pm"* → logs a completed sleep at those times.
> *"How much has she slept today?"* → reads the day and answers.

This project is **not** a Home Assistant add-on. The Home Assistant integration you may have seen
(`Woyken/huckleberry-homeassistant`) is just one consumer of the real engine,
[`Woyken/py-huckleberry-api`](https://github.com/Woyken/py-huckleberry-api). We use that library
directly via a small CLI, and expose it to Hermes Agent as a skill — no Home Assistant required.

---

## What's in here

| Path | Purpose |
| --- | --- |
| `huckleberry_cli/` | The `hb` command — JSON-output CLI over `py-huckleberry-api`. |
| `hermes-skill/huckleberry/` | The Hermes Agent skill (`SKILL.md` + launcher) that calls `hb`. |
| `install.sh` | One-shot installer: builds the CLI venv and installs the skill. |
| `tests/` | Offline unit + dispatch tests. |
| `PLAN.md` | The design/research write-up. |

---

## Prerequisites

1. **A Huckleberry account** (email + password). The CLI logs in as you.
2. **[`uv`](https://docs.astral.sh/uv/)** — used to provision Python 3.14 and an isolated venv.
   Install with `curl -fsSL https://astral.sh/uv/install.sh | sh` (the installer below will do
   this for you if it's missing).
3. **Hermes Agent**, installed and able to reach an LLM provider (e.g. an OpenRouter key):
   ```bash
   curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash
   source ~/.bashrc
   hermes setup        # choose your provider/model (OpenRouter works well)
   ```
4. **A Telegram bot token** from [@BotFather](https://t.me/BotFather) (free), for the gateway step.

> **Why Python 3.14?** The `py-huckleberry-api` release with explicit-timestamp logging (0.4.3)
> requires Python ≥ 3.14. The CLI runs in its **own** venv, completely separate from the Python
> Hermes Agent uses internally, so there's no conflict. `uv` fetches 3.14 automatically.

---

## Install

```bash
git clone <this repo> huckleberry-hermes
cd huckleberry-hermes
./install.sh
```

The installer:

1. Ensures `uv` is available.
2. Creates an isolated venv at `~/.huckleberry-hermes/venv` (Python 3.14) and installs the `hb`
   CLI plus the git-pinned `py-huckleberry-api`.
3. Copies the skill to `~/.hermes/skills/huckleberry/` so Hermes discovers it.

Then set your credentials (the CLI and the skill read these from the environment):

```bash
cp .env.example .env      # edit with your real values
# For your own shell testing, export them:
set -a; source .env; set +a
```

---

## Configure Hermes

1. **Provider/model** (if you didn't already): `hermes model` and pick e.g. OpenRouter + a Hermes model.
2. **Secrets.** When the skill first loads, Hermes prompts for the values it declares
   (`HUCKLEBERRY_EMAIL`, `HUCKLEBERRY_PASSWORD`, `HUCKLEBERRY_TIMEZONE`, optional
   `HUCKLEBERRY_CHILD`) and stores them securely; they're injected into the skill's sandbox.
3. **Telegram gateway:**
   ```bash
   hermes gateway setup    # choose Telegram, paste your BotFather token, set who may talk to it
   hermes gateway start    # long-lived process; run it on an always-on machine
   ```

Now message your bot: *"How did the baby sleep today?"* or *"Log a 120 ml formula bottle."*

---

## Try the CLI directly (recommended before wiring Telegram)

With the env vars exported, the `hb` command works on its own. Output is always one JSON object.

```bash
~/.huckleberry-hermes/venv/bin/hb children
~/.huckleberry-hermes/venv/bin/hb summary --range today --pretty
~/.huckleberry-hermes/venv/bin/hb log-bottle --amount 120 --type Formula --units ml --at "30m ago"
~/.huckleberry-hermes/venv/bin/hb log-sleep --start "13:00" --end "15:00"
~/.huckleberry-hermes/venv/bin/hb sleep start         # live timer, like the app button
~/.huckleberry-hermes/venv/bin/hb status              # current live timer state
```

### Command reference

**Discovery / status:** `children`, `whoami`, `status`

**Read / summarize** (all accept `--range today|yesterday|24h|48h|72h|7d|14d|30d` or `--start/--end`):
`summary`, `sleep-log`, `feed-log`, `diaper-log`, `pump-log`, `activity-log`, `health-log`
(temperature/medication), `growth-latest`, `foods-curated`, `foods-custom`, `add-food`

**Live timers:**
`sleep {start|pause|resume|cancel|complete}`,
`nursing {start|pause|resume|switch|cancel|complete} [--side left|right]`

**Log with explicit times:**

| Command | Key flags |
| --- | --- |
| `log-sleep` | `--start --end [--notes]` |
| `log-nursing` | `--start --end [--side] [--left-min] [--right-min]` |
| `log-bottle` | `--amount [--type] [--units ml\|oz] [--at]` |
| `log-pump` | `--total \| --left --right` `[--minutes] [--units] [--at] [--notes]` |
| `log-solids` | `--foods a,b,c [--reaction] [--at] [--notes]` |
| `log-diaper` | `--mode pee\|poo\|both\|dry [--pee] [--poo] [--color] [--consistency] [--rash] [--at] [--notes]` |
| `log-potty` | `--mode pee\|poo\|both\|dry --how satButDry\|wentPotty\|accident [--pee] [--poo] [--color] [--consistency] [--at] [--notes]` |
| `log-growth` | `[--weight] [--height] [--head] [--units metric\|imperial] [--at]` |
| `log-activity` | `--mode --start [--minutes] [--notes]` |

**Time inputs** (`--at/--start/--end`): `now`, `3h ago`, `-90m`, `1h30m ago`, `in 20m`, `9:30am`,
`13:00`, an ISO timestamp (`2026-06-30T13:00`), or a unix epoch.

---

## Testing

The runtime install (`install.sh`) does not include test dependencies. To run the suite, install
the `test` extra into a Python 3.14 environment from the repo:

```bash
uv run --python 3.14 --extra test pytest        # from the repo root
# or, in any venv:  pip install -e '.[test]' && pytest
```

The tests are offline (no network/credentials): they cover time parsing, summarization and
rendering against the **real** library models, plus CLI argument parsing and the JSON error path.

---

## Caveats & risks

- **Unofficial library.** `py-huckleberry-api` is a reverse-engineered Firebase client. It can
  break if Huckleberry changes their backend, and using an unofficial client carries a small
  inherent account risk. No official support.
- **Pinned to a git commit.** 0.4.3 isn't on PyPI yet; we pin a commit SHA for reproducibility.
  Revisit `pyproject.toml` when 0.4.x publishes.
- **Always-on.** For 3am logging, run `hermes gateway start` on a machine that stays awake
  (mini-PC, VPS, etc.), not a laptop that sleeps.
- **Deployment.** The skill launcher assumes Hermes runs on the same host as the CLI venv
  (the normal local setup). Docker/remote Hermes backends would need the venv baked into the image.
