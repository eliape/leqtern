"""
Charts and interactive demos the model shows in an answer (a Bloch sphere with sliders for its
angles, a plot of a solution): JavaScript written against the chat's own small library (see
frontend/src/visual/runtime.ts), run by the chat in a sealed frame in the app's style. Each is
kept on disk by its content's hash and put in the answer's text where the model made it, so the
discussion shows it again, still live. The chat says whether it drew; one that failed goes back
to the model once to be fixed.
"""

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from .llm import Event, ToolReply

# What the model is told about the library. Keep it in step with runtime.ts.
VISUAL_TOOL: dict[str, Any] = {
    "name": "show_visual",
    "description": (
        "Show a chart or an interactive demo in your answer, where you call it, drawn in the "
        "chat's own style. Use it for every plot, rather than matplotlib. Write JavaScript that "
        "runs in a sealed frame (no network) with these globals:\n"
        "- leq.plot(options): an Observable Plot chart (Plot.plot options; marks from Plot, "
        "e.g. Plot.lineY, Plot.line, Plot.dot, Plot.areaY, Plot.barY, Plot.ruleY, Plot.text; "
        "add tip: true for values on hover; the tooltip names each value by its axis label or "
        "data field, so name fields as a reader would, e.g. branch, not st). Label axes, "
        "e.g. x: {label: 't (s)'}. Where shapes and lengths matter (a pendulum, an orbit, a "
        "field of arrows), set aspectRatio: 1 so a unit is as long on x as on y, and no "
        "height; both axes then get ticks at one shared step. Choose ticks yourself with x: {ticks: [0, 0.5, 1]} "
        "(or ticks: 5 for about five) where round marks matter. "
        "Colour "
        "series with stroke or fill set to a field (a legend: color: {legend: true}).\n"
        "- Controls, below the visual; read .value: leq.slider({label, min, max, step, value, "
        "play}) (play: true adds a play button that sweeps it, for time or a phase), "
        "leq.toggle({label, value}) (a checkbox), leq.choice({label, options, value}) (2-5 "
        "buttons, one picked), leq.select({label, options, value}) (a dropdown, for more), "
        "leq.button({label, onClick, tone}) (an action: measure, reset, new sample; redraws "
        "after; tone 'primary' for the main action such as start or run, 'danger' for reset "
        "or clear, at most one of each, the rest plain). Buttons share one row; "
        "leq.buttons({label, columns}) starts a new group for the buttons after it, with a "
        "small heading and a grid of that many columns (e.g. gates in a 3-column grid, "
        "then the actions).\n"
        "- Layout: controls go below by default, and below is right for most visuals. "
        "leq.layout('right') puts them in a column beside the drawing; use it only for a "
        "3D view or square plot with at most four sliders, toggles or choices and no more "
        "than two buttons. leq.layout({controls, readouts}) places each part separately: "
        "readouts: 'right' stacks the notes beside the drawing, good for a 3D view with a few "
        "short readouts while the controls stay below.\n"
        "- leq.draw(fn): runs fn now and again whenever a control changes; return "
        "leq.plot(...) from it to redraw a chart, or move 3D objects in it.\n"
        "- leq.note(text): a small boxed readout, in a row under the visual; .set(text) "
        "changes it. Make one note per quantity rather than one long line. With an "
        "interactive visual, show live readouts of the main quantities it is about, written "
        "the way the topic writes them, with the current numbers filled in: the full "
        "expression rather than only one derived number. Round with leq.fmt(x) (2 decimals); "
        "leq.cfmt(re, im) writes a complex number.\n"
        "- leq.scene3d(): a 3D view the reader drags to turn, z up. Its parts: "
        "s.sphere({radius, opacity}), s.axes({length, labels}), s.arrow(to, {from, color, "
        "label}), s.point(at, {color}), s.line(points, {color}), s.label(text, at), "
        "s.surface((x, y) => z, {x: [a, b], y: [c, d]}). Each returns a handle: "
        "arrow.set(to, from?), point.set(at), line.set(points), label.set(at, text?). "
        "s.add(object) takes any THREE object.\n"
        "Labels, notes, control names and chart text (axis labels, legends, Plot.text) may "
        "hold $LaTeX$, e.g. x: {label: '$t$ (s)'}. leq.colors holds the 8 series "
        "colours in order; a color option may be an index into it. `data` is the data you "
        "passed. Example:\n"
        "const g = leq.slider({label: 'damping $\\\\gamma$', max: 1, value: 0.3})\n"
        "const r = leq.note()\n"
        "leq.draw(() => {\n"
        "  const pts = Array.from({length: 201}, (_, i) => ({t: i / 10, "
        "x: Math.exp(-g.value * i / 10) * Math.cos(3 * i / 10)}))\n"
        "  r.set(`$x(t) = e^{-${leq.fmt(g.value)}\\\\,t}\\\\cos 3t$`)\n"
        "  return leq.plot({x: {label: 't (s)'}, y: {label: 'x (m)'}, "
        "marks: [Plot.ruleY([0]), Plot.line(pts, {x: 't', y: 'x', tip: true})]})\n"
        "})"
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A short caption, e.g. Bloch sphere."},
            "code": {"type": "string", "description": "The JavaScript, as short as it can be."},
            "data": {"description": "Optional JSON the code reads as `data`."},
            "data_file": {
                "type": "string",
                "description": "Instead of data: the name of a JSON file your Python code "
                "saved in $OUTPUT_DIR in this answer, for computed data too long to write out.",
            },
        },
        "required": ["title", "code"],
    },
}


def without_data_file(spec: dict[str, Any]) -> dict[str, Any]:
    """The tool for answers that run no code: the data goes in the call itself."""
    schema = spec["input_schema"]
    properties = {k: v for k, v in schema["properties"].items() if k != "data_file"}
    return {**spec, "input_schema": {**schema, "properties": properties}}


# The step shown while the model writes a visual.
VISUAL_STEP = "Drawing a visual"

# What a visual's code may not mention: ways out of its frame or onto the network. The frame's
# sandbox and content security policy block most of them; this also stops it navigating itself
# to an address that carries what it was shown.
FORBIDDEN = re.compile(
    r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|Worker|location|"
    r"eval|Function|parent|opener|postMessage|cookie|localStorage|sessionStorage|href|srcdoc|"
    r"import)\b|\btop\s*\.|://|<\s*(a|form|iframe|img|link|meta|object|embed|script|base)\b",
    re.IGNORECASE,
)

# The largest a visual (its code and data) may be.
MAX_BYTES = 2_000_000
# How long the answer waits to hear whether a visual drew before going on.
REPORT_SECONDS = 8.0

VISUAL_ID = re.compile(r"^[0-9a-f]{32}$")


class VisualInput(BaseModel):
    title: str = Field(default="", max_length=200)
    code: str = Field(min_length=1)
    data: Any = None
    data_file: str = ""


def visual_markdown(visual_id: str) -> str:
    """Where a visual sits in an answer's text. The chat shows it there in its frame."""
    return f"\n\n![Visual](/api/visuals/{visual_id})\n\n"


class Visuals:
    """Visuals kept on disk, and the chat's word on whether each new one drew."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.waiting: dict[str, asyncio.Future[str | None]] = {}

    def keep(self, title: str, code: str, data: Any) -> str:
        body = json.dumps({"title": title, "code": code, "data": data}, ensure_ascii=False)
        if len(body.encode()) > MAX_BYTES:
            raise ValueError("The visual is too large: send less data.")
        visual_id = hashlib.sha256(body.encode()).hexdigest()[:32]
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{visual_id}.json"
        if not path.exists():
            path.write_text(body, encoding="utf-8")
        return visual_id

    def load(self, visual_id: str) -> dict[str, Any] | None:
        if not VISUAL_ID.match(visual_id):
            return None
        path = self.folder / f"{visual_id}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def expect(self, visual_id: str) -> asyncio.Future[str | None]:
        future: asyncio.Future[str | None] = asyncio.get_running_loop().create_future()
        self.waiting[visual_id] = future
        return future

    def report(self, visual_id: str, error: str | None) -> None:
        """The chat drew a visual (error None) or it failed."""
        future = self.waiting.pop(visual_id, None)
        if future and not future.done():
            future.set_result(error)

    async def outcome(self, visual_id: str, timeout: float = REPORT_SECONDS) -> str | None:
        """The error a new visual failed with, or None when it drew or no word came in time."""
        future = self.waiting.get(visual_id) or self.expect(visual_id)
        try:
            return await asyncio.wait_for(asyncio.shield(future), timeout)
        except TimeoutError:
            return None
        finally:
            self.waiting.pop(visual_id, None)


def visual_tool_run(visuals: Visuals, outputs: dict[str, Any]):
    """
    Runs show_visual: checks the code, keeps the visual, puts it in the text and waits to hear
    whether it drew. A failed one leaves the text and goes back to the model, which gets one
    more try per answer.
    """
    failures = 0

    async def show_visual(raw: dict[str, Any]):
        nonlocal failures
        try:
            given = VisualInput.model_validate(raw)
        except ValidationError as error:
            yield ToolReply(f"Invalid visual: {error.errors()[0]['msg']}", is_error=True)
            return
        found = FORBIDDEN.search(given.code)
        if found:
            yield ToolReply(
                f"Not shown: the code may not use `{found.group(0)}`. Visuals can't reach the "
                "network or leave their frame; draw with leq, Plot and THREE only.",
                is_error=True,
            )
            return
        data = given.data
        if given.data_file:
            name = Path(given.data_file).name
            if name not in outputs:
                saved = ", ".join(sorted(outputs)) or "none"
                yield ToolReply(
                    f"No JSON file {name} was saved in $OUTPUT_DIR in this answer (saved: "
                    f"{saved}). Save it with json.dump in the same run that computes it.",
                    is_error=True,
                )
                return
            data = outputs[name]
        try:
            visual_id = visuals.keep(given.title.strip(), given.code, data)
        except ValueError as error:
            yield ToolReply(str(error), is_error=True)
            return
        visuals.expect(visual_id)
        yield {"type": "text", "text": visual_markdown(visual_id)}
        error = await visuals.outcome(visual_id)
        if error is None:
            yield ToolReply("Shown. Carry on below it; refer to it as the figure above.")
            return
        failures += 1
        drop: Event = {"type": "drop_visual", "id": visual_id}
        yield drop
        if failures > 1:
            yield ToolReply(
                f"It failed again ({error}) and was removed. Don't try again: explain in words.",
                is_error=True,
            )
            return
        yield ToolReply(
            f"It failed in the reader's browser and was removed: {error}. Fix the code and "
            "call show_visual again.",
            is_error=True,
        )

    return show_visual


def visual_preview(_raw: dict[str, Any] | None, _done: bool) -> Event | None:
    return {"type": "step", "text": VISUAL_STEP}
