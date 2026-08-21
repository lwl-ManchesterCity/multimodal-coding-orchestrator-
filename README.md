# Multimodal ↔ Coder Orchestrator

[中文文档](README.zh.md) · English below

A reusable, framework-agnostic skill package for coordinating **one vision-capable agent (the *perceiver*)** with **one text-only coding agent (the *coder*)**.

The coder is the **primary producer**. The perceiver exists only to supply the eyes the coder lacks — and to be the impartial judge of whether the rendered result *looks* right.

---

## The problem

A strong coding model can't see. A vision model can see but is a mediocre coder. Forcing one agent to be both wastes the coder's strength and dilutes the perceiver's. So: split the roles and connect them with a **text contract**.

## The idea in one line

> Text is the only shared language. The perceiver turns visual input into a *structured text contract*; the coder does all the real code work; the perceiver then re-reads the rendered result and turns visual differences back into text feedback. The two agents never need to understand each other's modality — only the schema.

## Architecture

```
  screenshot / design / error image
              │
              ▼
      ┌──────────────┐
      │   perceiver   │  (vision)  ──►  perception.json   (structured contract)
      └──────────────┘
                                          │
                                          ▼
      ┌──────────────┐          perception + requirement
      │     coder     │  (text)  ──►  writes / fixes code
      └──────────────┘
              │
              ▼  run app → screenshot
      ┌──────────────┐
      │   perceiver   │  (vision, as judge) ──►  feedback.json (visual diff)
      └──────────────┘
              │
              ▼
      ┌──────────────┐
      │     coder     │  fixes exactly what feedback lists
      └──────────────┘
              │
        loop until verdict == "pass" (or max N iterations)
```

**Division of labor / ground truth**

| Concern | Judge |
|---|---|
| Visual correctness (layout, colors, spacing, pixels) | **perceiver** |
| Code / logic correctness (types, tests, behavior) | **coder** |

Neither agent crosses the line: the coder never asks for images; the perceiver never writes code.

## Directory layout

```
multimodal-coding-orchestrator/
├── SKILL.md                          # the orchestration workflow (the "skill")
├── agents/
│   ├── perceiver.md                  # vision agent definition
│   └── coder.md                      # text-only coding agent definition
├── schemas/
│   ├── perception.schema.json        # perceiver → coder contract
│   └── feedback.schema.json          # perceiver(judge) → coder contract
├── scripts/
│   └── perceive.py                   # deterministic glue: capture / diff / validate
└── LICENSE
```

## The contract (the heart of the whole thing)

Two JSON schemas. Everything hangs off them.

1. **`perception.schema.json`** — what the perceiver emits after looking at an image: a natural-language `summary`, an inferred `intent`, a list of `elements` (with `bbox`, `color`, `text`, `a11y`…), a `layout`, and an explicit `occludedOrAmbiguous` list for anything it couldn't read clearly.

2. **`feedback.schema.json`** — what the perceiver emits as the acceptance judge: a `verdict` (`pass`/`fix`/`blocked`) and a list of `issues`, each with a concrete `expected` vs `actual` and an actionable `fix`, plus `positiveNotes` so the coder doesn't over-change.

The coder never touches an image — it reads only these two JSON objects. That is what makes the collaboration *constrained* rather than "two models politely hoping they understand each other."

## Install

**As a Claude Code skill**

```bash
# skill (workflow + schemas + scripts)
cp -R . ~/.claude/skills/multimodal-coding-orchestrator
# agents (perceiver + coder)
cp agents/perceiver.md ~/.claude/agents/perceiver.md
cp agents/coder.md     ~/.claude/agents/coder.md
```

Then in any project, invoke `/multimodal-coding-orchestrator` (or just describe a visual-to-code task) and make sure `perceiver` runs on a vision-capable model and `coder` on your strongest coding model.

**As a reference for another framework (Agent SDK, LangGraph, CrewAI…)**

`schemas/` + the workflow in `SKILL.md` are framework-agnostic. Wire `perceiver` and `coder` as two nodes/agents that exchange only these JSON objects, and route deterministically per the loop below.

## Usage

Drop a screenshot of a UI you want built, or a screenshot of a broken UI you want fixed, alongside a text description, and run the loop:

```
perceive (image → perception.json)
   → code   (perception + requirement → code)
   → run    (build/launch → screenshot)
   → verify (screenshot → feedback.json)
   → fix    (feedback → code)
   → …      (repeat until pass)
```

### Helper script

`scripts/perceive.py` handles the deterministic steps that code does better than a model:

```bash
# screenshot the running app (macOS / Linux / Windows)
python3 scripts/perceive.py capture --out shot.png

# find changed regions between expected & actual (so the judge re-reads only what changed)
python3 scripts/perceive.py diff --expected a.png --actual b.png --out diff.json

# enforce the contract — reject malformed perceiver output
python3 scripts/perceive.py validate --schema schemas/feedback.schema.json --data feedback.json
```

`diff` requires `pillow` + `numpy`; `validate` requires `jsonschema`. Install: `pip install pillow numpy jsonschema`.

## Why this works

A prompt is a *request* ("please communicate well"); the schemas are a *rule*. When the perceiver's output must validate against `perception.schema.json` or be rejected, format-drift — the #1 failure mode of heterogeneous multi-agent systems — becomes a hard error, not a hope.

## License

MIT — see [LICENSE](LICENSE). Use it, fork it, ship it. Contributions welcome.
