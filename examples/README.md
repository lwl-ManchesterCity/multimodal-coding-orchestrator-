# End-to-end demo

`demo.py` runs the full **perceive → code → render → verify → fix** loop from `SKILL.md`, using the real Anthropic SDK.

## Prerequisites

```bash
pip install anthropic jsonschema
# optional, for the visual-verify step:
pip install playwright && playwright install chromium
# optional, for auto-generating a sample input image:
pip install pillow
```

## Run

```bash
export ANTHROPIC_API_KEY=sk-ant-...

# generate a sample login-card image and build HTML to match it
python3 demo.py

# use your own screenshot
python3 demo.py --input my-ui.png

# offline: exercise the loop logic with canned responses (no API key)
python3 demo.py --mock
```

## What you should see

With Playwright installed, the loop converges in two passes:

1. `perceive` — the perceiver reads the image and emits `perception.json`.
2. `code` — the coder (text-only) builds HTML. In `--mock` mode its first pass is
   deliberately wrong (a gray button instead of `#E53935`).
3. `render` — Playwright screenshots the HTML.
4. `verify` — the perceiver acts as judge and reports the button color as a `fix`.
5. `code` — the coder receives `feedback.json` and fixes exactly that issue.
6. `verify` → `pass`.

The two agents never share a modality: the coder reads only `perception.json` and
`feedback.json`; the perceiver reads only pixels.

## Models

Both agents default to `claude-opus-5`. Override via env vars if you want the
perceiver on a different (vision) model and the coder on your strongest coding model:

```bash
PERCEIVER_MODEL=claude-opus-5 CODER_MODEL=claude-opus-5 python3 demo.py
```
