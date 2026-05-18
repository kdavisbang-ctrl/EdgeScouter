"""
Anthropic API wrapper for football film analysis.

Two-stage pipeline:
  1. analyze_batch(frames)  -> structured partial observations per batch.
     Frames are sampled across the film; Claude focuses on a slice at a time so
     observations stay grounded in what's visible.
  2. synthesize(observations) -> validated ScoutingReport dict.
     A second call reconciles all partial observations into the canonical
     report schema the PDF renderer expects.

Failure isolation: each batch call is independent. If one batch errors, its
exception is logged and the others still contribute to synthesis.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import anthropic
from pydantic import ValidationError

from pdf_renderer import ScoutingReport

logger = logging.getLogger(__name__)


VISION_MODEL = "claude-opus-4-7"

BATCH_ANALYSIS_PROMPT = """You are a football scout reviewing frames from game film.

You'll see {n_frames} still frames sampled from the film. Each frame is labeled \
with its timestamp. Study what is visible — formations, alignments, personnel \
groupings, route concepts, pursuit angles, blocking schemes, special teams setups.

Return a structured JSON object summarizing what you can observe in *this batch \
of frames*. Be specific and grounded in what is actually visible. If something \
isn't observable from these frames, leave it empty rather than guessing.

You are looking at one slice of the film. Other slices are being analyzed \
separately, and a final pass will reconcile everything into a full scouting \
report — so don't worry about completeness here. Focus on accurate observations \
of what's in front of you."""

PARTIAL_OBSERVATIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "formations_observed": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Offensive and defensive formations / personnel groupings visible.",
        },
        "offense_notes": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Notes about offensive scheme, tendencies, key personnel performance.",
        },
        "defense_notes": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Notes about defensive scheme, coverages, pressure packages, key personnel.",
        },
        "special_teams_notes": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Notes about kicking, returns, and coverage units (if visible).",
        },
        "team_identifiers": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Anything visible that identifies the team — colors, logos, names on jerseys, stadium markings.",
        },
        "game_context_clues": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Visible context — scoreboard, weather, field conditions, broadcast vs all-22 angle.",
        },
    },
    "required": [
        "formations_observed",
        "offense_notes",
        "defense_notes",
        "special_teams_notes",
        "team_identifiers",
        "game_context_clues",
    ],
    "additionalProperties": False,
}


SYNTHESIS_SYSTEM_PROMPT = """You are a head football coach building a scouting \
report on an upcoming opponent. You've been given structured observations from \
your scouts who reviewed different slices of the opponent's game film.

Your job is to synthesize those observations into a single, actionable scouting \
report your coordinators can use to game-plan against this opponent.

Guidelines:
- Be specific and tactical. "They run a lot" is useless. "They run inside zone \
out of 11-personnel on 1st-and-10 from their own territory" is useful.
- Every "how to exploit" recommendation must connect to a concrete observation. \
Don't invent weaknesses that aren't grounded in what your scouts saw.
- If the scouts couldn't identify something (e.g., camera angle obscured the \
secondary), say what you don't know rather than guessing.
- The "Top 5 Keys to Victory" should be the highest-leverage items — the things \
that, if executed, give the biggest edge.
- Use the team's actual name/identity if your scouts identified it. If not, use \
something descriptive like "the opponent" or based on jersey colors.

Output the report in the required JSON schema."""

_POSITION_SCHEMA = {
    "type": "object",
    "properties": {
        "observations": {"type": "string"},
        "exploit": {"type": "string"},
    },
    "required": ["observations", "exploit"],
    "additionalProperties": False,
}

REPORT_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "team_identified": {
            "type": "string",
            "description": "Best identification of the team (name, colors, school) — or 'Unknown opponent' if not identifiable.",
        },
        "game_context": {
            "type": "string",
            "description": "What kind of film this is, camera angle, approximate game situation.",
        },
        "overall_assessment": {
            "type": "object",
            "properties": {
                "strengths": {"type": "array", "items": {"type": "string"}},
                "weaknesses": {"type": "array", "items": {"type": "string"}},
                "tendencies": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["strengths", "weaknesses", "tendencies"],
            "additionalProperties": False,
        },
        "offense": {
            "type": "object",
            "properties": {
                "scheme": {"type": "string"},
                "how_to_beat": {"type": "array", "items": {"type": "string"}},
                "positions": {
                    "type": "object",
                    "properties": {
                        "quarterback": _POSITION_SCHEMA,
                        "running_backs": _POSITION_SCHEMA,
                        "offensive_line": _POSITION_SCHEMA,
                        "receivers_te": _POSITION_SCHEMA,
                    },
                    "required": ["quarterback", "running_backs", "offensive_line", "receivers_te"],
                    "additionalProperties": False,
                },
            },
            "required": ["scheme", "how_to_beat", "positions"],
            "additionalProperties": False,
        },
        "defense": {
            "type": "object",
            "properties": {
                "scheme": {"type": "string"},
                "how_to_beat": {"type": "array", "items": {"type": "string"}},
                "positions": {
                    "type": "object",
                    "properties": {
                        "defensive_line": _POSITION_SCHEMA,
                        "linebackers": _POSITION_SCHEMA,
                        "secondary": _POSITION_SCHEMA,
                    },
                    "required": ["defensive_line", "linebackers", "secondary"],
                    "additionalProperties": False,
                },
            },
            "required": ["scheme", "how_to_beat", "positions"],
            "additionalProperties": False,
        },
        "special_teams": {
            "type": "object",
            "properties": {
                "kicking_game": _POSITION_SCHEMA,
                "return_game": _POSITION_SCHEMA,
                "coverage_units": _POSITION_SCHEMA,
            },
            "required": ["kicking_game", "return_game", "coverage_units"],
            "additionalProperties": False,
        },
        "top_5_keys_to_victory": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 5,
            "maxItems": 5,
        },
    },
    "required": [
        "team_identified",
        "game_context",
        "overall_assessment",
        "offense",
        "defense",
        "special_teams",
        "top_5_keys_to_victory",
    ],
    "additionalProperties": False,
}


@dataclass
class FrameInput:
    path: Path
    timestamp: str  # HH:MM:SS


def _encode_image(path: Path) -> tuple[str, str]:
    """Return (media_type, base64_data) for the given image file."""
    suffix = path.suffix.lower()
    media_type = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(suffix, "image/jpeg")
    data = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    return media_type, data


class ClaudeAnalyzer:
    """
    Two-stage analyzer: batch frames → synthesize into a scouting report.

    Sync interface. Designed to be called from the pipeline orchestrator on a
    worker thread so the FastAPI event loop isn't blocked.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = VISION_MODEL,
        batch_size: int = 18,
        progress_callback=None,
    ):
        api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Add it to backend/.env or your environment."
            )
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.batch_size = batch_size
        self.progress_callback = progress_callback

    # -------------------------------------------------------------------
    # Public API
    # -------------------------------------------------------------------

    def analyze(self, frames: list[FrameInput]) -> dict:
        """
        Analyze all frames and return a validated ScoutingReport dict.

        Raises if Claude returns a response that doesn't match the schema.
        """
        if not frames:
            raise ValueError("No frames provided for analysis.")

        batches = [
            frames[i : i + self.batch_size]
            for i in range(0, len(frames), self.batch_size)
        ]
        total = len(batches)
        logger.info(
            "Analyzing %d frames in %d batches of up to %d",
            len(frames), total, self.batch_size,
        )

        # Track completion order separately from submission order so progress
        # only ever goes forward (parallel batches can finish out of order).
        completed = 0
        lock = threading.Lock()

        def progress_tick():
            nonlocal completed
            with lock:
                completed += 1
                done = completed
            if self.progress_callback:
                # Batch analysis spans 50% → 85% of the progress bar.
                progress = 50 + int(35 * done / total)
                self.progress_callback("analyzing", progress)

        observations: list[dict] = []
        with ThreadPoolExecutor(max_workers=min(4, total)) as pool:
            futures = {
                pool.submit(self._analyze_batch_safe, batch, i, total): i
                for i, batch in enumerate(batches)
            }
            for future in as_completed(futures):
                result = future.result()
                progress_tick()
                if result is not None:
                    observations.append(result)

        if not observations:
            raise RuntimeError("All analysis batches failed — cannot synthesize report.")

        logger.info("Synthesizing report from %d successful batches", len(observations))
        if self.progress_callback:
            self.progress_callback("synthesizing", 90)
        return self._synthesize(observations)

    # -------------------------------------------------------------------
    # Stage 1: per-batch analysis
    # -------------------------------------------------------------------

    def _analyze_batch_safe(self, batch: list[FrameInput], idx: int, total: int) -> Optional[dict]:
        """Wrapper that catches batch failures and logs instead of raising."""
        try:
            return self._analyze_batch(batch)
        except Exception as e:  # noqa: BLE001 — batch isolation is the point
            logger.exception("Batch %d/%d failed: %s", idx + 1, total, e)
            return None

    def _analyze_batch(self, batch: list[FrameInput]) -> dict:
        """Send one batch of frames to Claude and return partial observations."""
        content: list[dict] = [
            {
                "type": "text",
                "text": BATCH_ANALYSIS_PROMPT.format(n_frames=len(batch)),
            }
        ]
        for frame in batch:
            media_type, data = _encode_image(frame.path)
            content.append(
                {
                    "type": "text",
                    "text": f"Frame at {frame.timestamp}:",
                }
            )
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    },
                }
            )

        response = self.client.messages.create(
            model=self.model,
            max_tokens=4096,
            output_config={
                "format": {
                    "type": "json_schema",
                    "schema": PARTIAL_OBSERVATIONS_SCHEMA,
                },
                "effort": "medium",
            },
            messages=[{"role": "user", "content": content}],
        )
        text = next((b.text for b in response.content if b.type == "text"), "")
        return json.loads(text)

    # -------------------------------------------------------------------
    # Stage 2: synthesis
    # -------------------------------------------------------------------

    def _synthesize(self, observations: list[dict]) -> dict:
        """Aggregate partial observations into the canonical scouting report."""
        user_content = (
            "Here are the structured observations from your scouts. Each block "
            "is one scout's notes from a slice of the film.\n\n"
            + "\n\n---\n\n".join(
                f"Scout {i + 1}:\n{json.dumps(obs, indent=2)}"
                for i, obs in enumerate(observations)
            )
            + "\n\nSynthesize these into a full scouting report following the JSON schema."
        )

        response = self.client.messages.create(
            model=self.model,
            max_tokens=16000,
            system=[
                {
                    "type": "text",
                    "text": SYNTHESIS_SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            thinking={"type": "adaptive"},
            output_config={
                "format": {
                    "type": "json_schema",
                    "schema": REPORT_JSON_SCHEMA,
                },
                "effort": "high",
            },
            messages=[{"role": "user", "content": user_content}],
        )

        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            report = json.loads(text)
            # Validate against the same pydantic model the renderer uses, so a
            # bad response surfaces here rather than blowing up the template.
            ScoutingReport.model_validate(report)
            return report
        except (json.JSONDecodeError, ValidationError) as e:
            logger.exception("Synthesis response failed validation: %s", e)
            logger.error("Raw response: %s", text)
            raise RuntimeError(f"Synthesis returned an invalid report: {e}") from e
