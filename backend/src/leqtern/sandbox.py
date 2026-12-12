"""
Code the model runs while answering, in Anthropic's sandbox (the code execution tool): to check
a calculation before giving it, or to draw a plot. Nothing runs on this machine. The chat shows
each run as a quiet step the reader can open to see the code and what it printed, and plots
saved to $OUTPUT_DIR appear in the answer where the model made them.
"""

import json
import logging
from pathlib import Path
from typing import Any

from .images import IMAGE_TYPES, keep_image

logger = logging.getLogger(__name__)

CODE_TOOL = {"type": "code_execution_20260521", "name": "code_execution"}

# The step the chat shows while code runs ("Running code…", then "Ran code").
CODE_STEP = "Running code"

# The model's tool calls that run code, and the blocks that carry what came of them.
CODE_CALLS = {"code_execution", "bash_code_execution", "text_editor_code_execution"}
CODE_RESULTS = {
    "code_execution_tool_result",
    "bash_code_execution_tool_result",
    "text_editor_code_execution_tool_result",
}

# The most of a run's output the chat keeps; the rest is cut.
MAX_OUTPUT = 4000
# The most plots one answer shows.
MAX_PLOTS = 6
# The largest JSON file a run may save for a visual to show.
MAX_DATA = 2_000_000


def code_of(block: Any) -> str:
    """The code or command a call runs, for the reader; empty for one that only views a file."""
    given = block.input if isinstance(block.input, dict) else {}
    if block.name == "text_editor_code_execution":
        path = given.get("path", "")
        if given.get("command") == "create":
            return f"# {path}\n{given.get('file_text', '')}".rstrip()
        if given.get("command") == "str_replace":
            return f"# {path}: changed\n{given.get('new_str', '')}".rstrip()
        return ""
    return str(given.get("code") or given.get("command") or "").rstrip()


def cut(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT].rstrip() + "\n…"


def result_of(block: Any) -> tuple[str, list[str]]:
    """What a run printed (its errors when it failed), and the ids of the files it saved."""
    content = block.content
    kind = getattr(content, "type", "")
    if kind.endswith("_error"):
        return f"(The run failed: {getattr(content, 'error_code', 'error')}.)", []
    if kind not in ("bash_code_execution_result", "code_execution_result"):
        return "", []  # A file written or viewed: nothing to show.
    output = (content.stdout or "").rstrip()
    if content.return_code != 0 and content.stderr:
        output = "\n".join(filter(None, [output, content.stderr.rstrip()]))
    files = [f.file_id for f in content.content or [] if getattr(f, "file_id", None)]
    return cut(output), files


async def fetch_plots(
    client: Any, file_ids: list[str], folder: Path | None, outputs: dict[str, Any] | None = None
) -> list[str]:
    """
    Keep the images among the files a run saved, as ids for /api/images, and delete every file
    from the Files API so they don't pile up there. JSON files go in `outputs` by name, for
    visuals to show; other files are not shown.
    """
    kept: list[str] = []
    for file_id in file_ids:
        try:
            meta = await client.files.retrieve_metadata(file_id)
            name = Path(getattr(meta, "filename", "") or "").name
            size = getattr(meta, "size_bytes", 0) or 0
            if outputs is not None and name.endswith(".json") and size <= MAX_DATA:
                data = await (await client.files.download(file_id)).read()
                try:
                    outputs[name] = json.loads(data)
                except ValueError:
                    logger.warning("A code run saved %s, which is not JSON", name)
            elif folder and meta.mime_type in IMAGE_TYPES and len(kept) < MAX_PLOTS:
                data = await (await client.files.download(file_id)).read()
                kept.append(keep_image(folder, data, meta.mime_type))
        except Exception:
            logger.warning("Could not fetch the file %s a code run saved", file_id, exc_info=True)
        try:
            await client.files.delete(file_id)
        except Exception:
            logger.warning("Could not delete the file %s", file_id, exc_info=True)
    return kept


def plot_markdown(image_id: str) -> str:
    """A plot in the answer's text, where the model made it. The chat shows only such images."""
    return f"\n\n![Plot](/api/images/{image_id})\n\n"
