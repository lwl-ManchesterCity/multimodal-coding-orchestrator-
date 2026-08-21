#!/usr/bin/env python3
"""
End-to-end demo of the "perceive -> code -> render -> verify -> fix" loop that
SKILL.md describes. Two agents collaborate through a text contract:

  perceiver (vision)  ->  perception.json  (schemas/perception.schema.json)
  coder    (text)     ->  HTML
  perceiver (judge)   ->  feedback.json    (schemas/feedback.schema.json)
  coder    (text)     ->  fixes, repeat until "pass"

Run for real:
  export ANTHROPIC_API_KEY=...
  python3 demo.py                       # generates a sample UI image, builds HTML
  python3 demo.py --input my-ui.png     # use your own screenshot

Run offline (no API key) to exercise the loop logic:
  python3 demo.py --mock

Dependencies:
  required:  anthropic, jsonschema
  optional:  playwright (+ chromium) for the visual-verify step,
             pillow for sample-image generation
"""

import argparse
import base64
import json
import os
import re
import sys

PERCEIVER_MODEL = os.environ.get("PERCEIVER_MODEL", "claude-opus-5")
CODER_MODEL = os.environ.get("CODER_MODEL", "claude-opus-5")
MAX_ITERS = int(os.environ.get("MAX_ITERS", "5"))

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA_DIR = os.path.join(HERE, "..", "schemas")


def load_schema(name):
    with open(os.path.join(SCHEMA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def _media_type(path):
    return "image/png" if path.lower().endswith(".png") else "image/jpeg"


def extract_json(text):
    """Pull the first JSON object out of a model reply (handles ```json fences)."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in reply")
    return json.loads(text[start:end + 1])


def extract_html(text):
    m = re.search(r"```html\s*(.*?)```", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    m = re.search(r"```\s*(.*?)```", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    return text.strip()


def _validate(data, schema):
    """Enforce the contract. jsonschema is optional but recommended."""
    try:
        import jsonschema
    except ImportError:
        print("    [warn] jsonschema not installed; skipping strict validation "
              "(pip install jsonschema)")
        return
    jsonschema.validate(data, schema)


# ---- fixtures for --mock mode ------------------------------------------

PERCEPTION_FIXTURE = {
    "summary": "A centered login card on a light gray background with a title, "
               "two labeled inputs, and a red primary button.",
    "intent": {
        "goal": "Recreate this login card as a single HTML page.",
        "constraints": ["primary button color #E53935"],
        "assumptions": [],
    },
    "elements": [
        {"id": "card", "type": "card", "text": "",
         "bbox": {"x": 160, "y": 60, "w": 280, "h": 320}},
        {"id": "title", "type": "text", "text": "Sign in",
         "bbox": {"x": 190, "y": 100, "w": 120, "h": 30}},
        {"id": "email", "type": "input", "text": "Email",
         "bbox": {"x": 190, "y": 140, "w": 220, "h": 40}},
        {"id": "password", "type": "input", "text": "Password",
         "bbox": {"x": 190, "y": 195, "w": 220, "h": 40}},
        {"id": "submit", "type": "button", "text": "Sign in",
         "bbox": {"x": 190, "y": 250, "w": 220, "h": 45}, "color": "#E53935"},
    ],
    "layout": {"columns": 1, "stack": "vertical"},
    "occludedOrAmbiguous": [],
}

# First coder pass is deliberately wrong (gray button); the loop should fix it.
FIRST_HTML = """<!doctype html><html><head><style>
body{font-family:system-ui;background:#f2f2f2;display:flex;align-items:center;
justify-content:center;height:100vh;margin:0}
.card{background:#fff;border:1px solid #e0e0e0;border-radius:12px;padding:40px;width:280px}
input{display:block;width:100%;box-sizing:border-box;margin:8px 0 16px;padding:10px;
border:1px solid #bbb;border-radius:4px}
button{width:100%;padding:12px;border:none;border-radius:6px;background:#9e9e9e;color:#fff}
</style></head><body><div class="card"><h1>Sign in</h1>
<label>Email</label><input type="email">
<label>Password</label><input type="password">
<button>Sign in</button></div></body></html>"""

FIXED_HTML = FIRST_HTML.replace("background:#9e9e9e", "background:#E53935")

FIX_FEEDBACK = {
    "verdict": "fix",
    "issues": [{
        "id": "i1", "severity": "major", "elementRef": "submit",
        "description": "submit button should be #E53935 but is gray",
        "expected": "#E53935", "actual": "#9e9e9e",
        "fix": "set the button background-color to #E53935",
    }],
    "positiveNotes": ["card layout and input fields match"],
}

PASS_FEEDBACK = {"verdict": "pass", "issues": []}


class _Block:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _Resp:
    def __init__(self, text):
        self.content = [_Block(text)]
        self.stop_reason = "end_turn"


class MockClient:
    """Offline stand-in for the Anthropic client, keyed off each agent's system prompt."""

    def __init__(self):
        self.verify_calls = 0
        self.messages = self._Messages(self)

    class _Messages:
        def __init__(self, parent):
            self.p = parent

        def create(self, **kw):
            system = kw.get("system") or ""
            if system.startswith("You are a text-only coding agent"):
                msg = kw["messages"][0]["content"]
                return _Resp(FIXED_HTML if "Visual issues to fix" in msg else FIRST_HTML)
            if system.startswith("You are the visual-acceptance judge"):
                self.p.verify_calls += 1
                fb = FIX_FEEDBACK if self.p.verify_calls == 1 else PASS_FEEDBACK
                return _Resp(json.dumps(fb))
            return _Resp(json.dumps(PERCEPTION_FIXTURE))


# ---- the two agents -----------------------------------------------------

class Perceiver:
    """Vision agent. perceive() -> perception dict; verify() -> feedback dict."""

    def __init__(self, client, model):
        self.client = client
        self.model = model
        self.perception_schema = load_schema("perception.schema.json")
        self.feedback_schema = load_schema("feedback.schema.json")

    def _call(self, system, content, schema, max_tokens=8000):
        last_error = None
        for _ in range(2):
            blocks = list(content)
            if last_error:
                blocks.append({"type": "text", "text":
                    f"\n\nYour previous output was REJECTED: {last_error}\n"
                    "Output ONLY valid JSON that conforms to the schema."})
            resp = self.client.messages.create(
                model=self.model, max_tokens=max_tokens,
                system=system, messages=[{"role": "user", "content": blocks}],
            )
            text = next((b.text for b in resp.content if b.type == "text"), "")
            try:
                data = extract_json(text)
                _validate(data, schema)
                return data
            except Exception as e:  # parse or validation failure -> retry once
                last_error = str(e)
        raise RuntimeError(f"perceiver produced no valid JSON after retries: {last_error}")

    def _image_block(self, path):
        b64 = base64.standard_b64encode(open(path, "rb").read()).decode()
        return {"type": "image", "source":
                {"type": "base64", "media_type": _media_type(path), "data": b64}}

    def perceive(self, image_path):
        system = ("You are a vision-capable perception agent (the 'perceiver'). "
                  "Read the image and describe it as structured data for a coding "
                  "agent that cannot see images. Output ONLY a JSON object. Never write code.")
        content = [
            self._image_block(image_path),
            {"type": "text", "text": (
                "Describe this UI screenshot as a JSON object conforming exactly to "
                "this JSON Schema (only the fields it defines, no extra keys):\n"
                + json.dumps(self.perception_schema))},
        ]
        return self._call(system, content, self.perception_schema)

    def verify(self, screenshot_path, requirement):
        system = ("You are the visual-acceptance judge (the 'perceiver'). Compare "
                  "the rendered UI to the requirement and report VISUAL issues only. "
                  "Output ONLY a JSON object.")
        content = [
            self._image_block(screenshot_path),
            {"type": "text", "text": (
                f"Requirement: {requirement}\n\n"
                "Judge whether the screenshot matches the requirement. Output a "
                "feedback object conforming to this JSON Schema:\n"
                + json.dumps(self.feedback_schema))},
        ]
        return self._call(system, content, self.feedback_schema)


class Coder:
    """Text-only coding agent. Never sees images."""

    def __init__(self, client, model):
        self.client = client
        self.model = model

    def code(self, perception, requirement, feedback=None):
        system = ("You are a text-only coding agent (the 'coder'). You cannot see "
                  "images. Treat the structured perception below as the authoritative "
                  "description of the target UI. Write clean, standalone HTML with "
                  "inline CSS.")
        parts = [
            f"# Requirement\n{requirement}\n",
            "# Structured perception (from the perceiver)\n"
            + json.dumps(perception, indent=2),
        ]
        if feedback:
            parts.append("# Visual issues to fix\n" + json.dumps(feedback, indent=2)
                         + "\nFix EXACTLY these issues; respect positiveNotes.")
        parts.append("\nOutput the complete HTML page wrapped in a single ```html code fence.")
        resp = self.client.messages.create(
            model=self.model, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": "\n\n".join(parts)}],
        )
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return extract_html(text)


# ---- deterministic glue -------------------------------------------------

def render(html, out_png):
    """Screenshot the HTML with Playwright. Returns path, or None if unavailable."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
        page_path = f.name
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto("file://" + page_path)
            page.screenshot(path=out_png)
            browser.close()
    finally:
        os.unlink(page_path)
    return out_png


def generate_sample_image(path):
    """Draw a simple login card so the demo runs with no input image."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("pillow not installed and no --input given; install pillow or pass --input")
        sys.exit(1)
    img = Image.new("RGB", (600, 420), "#f2f2f2")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([160, 60, 440, 380], radius=12, fill="#ffffff", outline="#e0e0e0")
    d.text((190, 100), "Sign in", fill="#111111")
    d.rounded_rectangle([190, 140, 410, 180], radius=4, fill="#ffffff", outline="#bbbbbb")
    d.rounded_rectangle([190, 195, 410, 235], radius=4, fill="#ffffff", outline="#bbbbbb")
    d.rounded_rectangle([190, 250, 410, 295], radius=6, fill="#E53935")
    d.text((285, 265), "Sign in", fill="#ffffff")
    img.save(path)


# ---- the loop -----------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="input UI screenshot (generated if omitted)")
    ap.add_argument("--requirement",
                    default="Recreate the UI shown in the image as a single HTML page.")
    ap.add_argument("--out", default="out.html")
    ap.add_argument("--mock", action="store_true",
                    help="offline smoke-test of the loop logic (no API key)")
    args = ap.parse_args()

    if args.mock:
        client = MockClient()
    else:
        try:
            import anthropic
        except ImportError:
            print("anthropic not installed; pip install anthropic")
            sys.exit(1)
        client = anthropic.Anthropic()

    image = args.input or "sample.png"
    if not os.path.exists(image):
        generate_sample_image(image)

    perceiver = Perceiver(client, PERCEIVER_MODEL)
    coder = Coder(client, CODER_MODEL)

    print(f"[1] perceive: {image}")
    perception = perceiver.perceive(image)
    print(f"    summary: {perception.get('summary', '')[:80]}")

    feedback = None
    for i in range(1, MAX_ITERS + 1):
        print(f"[2] code (iter {i})" + ("  <-- fixing issues" if feedback else ""))
        html = coder.code(perception, args.requirement, feedback)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"    wrote {args.out}")

        print("[3] render")
        shot = render(html, "shot.png")
        if shot is None:
            if args.mock:
                shot = image  # offline: judge the input image itself
            else:
                print("    playwright not installed -> skipped visual verify "
                      "(pip install playwright && playwright install chromium)")
                print(f"    done: HTML written to {args.out} (no visual verification ran)")
                return

        print("[4] verify")
        feedback = perceiver.verify(shot, args.requirement)
        verdict = feedback.get("verdict")
        n = len(feedback.get("issues", []))
        print(f"    verdict: {verdict} ({n} issue(s))")
        if verdict == "pass":
            print(f"done: {args.out} passes visual acceptance")
            return
        if verdict == "blocked":
            print("blocked:", json.dumps(feedback.get("issues", []), indent=2))
            return

    print(f"stopped after {MAX_ITERS} iterations; remaining issues:")
    print(json.dumps(feedback.get("issues", []), indent=2))


if __name__ == "__main__":
    main()
