"""
PDF renderer for football scouting reports.

Decoupled from the rest of the pipeline. Given a validated report dict + optional
appendix frames, produces a PDF using Jinja2 + WeasyPrint.

Run this file directly to produce `smoke-test.pdf` with mock data — useful for
iterating on the template without running the full pipeline.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field, ValidationError
from weasyprint import HTML

TEMPLATE_DIR = Path(__file__).parent / "templates"

POSITION_LABELS = {
    "quarterback": "Quarterback",
    "running_backs": "Running Backs",
    "offensive_line": "Offensive Line",
    "receivers_te": "Receivers / Tight End",
    "defensive_line": "Defensive Line",
    "linebackers": "Linebackers",
    "secondary": "Secondary",
    "kicking_game": "Kicking Game",
    "return_game": "Return Game",
    "coverage_units": "Coverage Units",
}


# ---------------------------------------------------------------------------
# Schema (pydantic) — validates Claude's output before we hand it to Jinja.
# A missing key here would blow up the template; validating up front gives
# us a clean error path instead.
# ---------------------------------------------------------------------------

class PositionAnalysis(BaseModel):
    observations: str
    exploit: str


class OverallAssessment(BaseModel):
    strengths: list[str]
    weaknesses: list[str]
    tendencies: list[str]


class OffensePositions(BaseModel):
    quarterback: PositionAnalysis
    running_backs: PositionAnalysis
    offensive_line: PositionAnalysis
    receivers_te: PositionAnalysis


class DefensePositions(BaseModel):
    defensive_line: PositionAnalysis
    linebackers: PositionAnalysis
    secondary: PositionAnalysis


class OffenseBreakdown(BaseModel):
    scheme: str
    how_to_beat: list[str]
    positions: OffensePositions


class DefenseBreakdown(BaseModel):
    scheme: str
    how_to_beat: list[str]
    positions: DefensePositions


class SpecialTeams(BaseModel):
    kicking_game: PositionAnalysis
    return_game: PositionAnalysis
    coverage_units: PositionAnalysis


class ScoutingReport(BaseModel):
    team_identified: str
    game_context: str
    overall_assessment: OverallAssessment
    offense: OffenseBreakdown
    defense: DefenseBreakdown
    special_teams: SpecialTeams
    top_5_keys_to_victory: list[str] = Field(min_length=5, max_length=5)


class FrameRef(BaseModel):
    path: str
    timestamp: str
    caption: Optional[str] = None


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------

def render_report(
    report: dict,
    frames: Optional[Sequence[dict]] = None,
    prepared_for: Optional[str] = None,
    output_path: Optional[Path] = None,
) -> bytes:
    """
    Render a scouting report to PDF.

    Args:
        report: Dict matching the ScoutingReport schema (validated here).
        frames: Optional appendix frames — list of {path, timestamp, caption}.
        prepared_for: Optional cover-page line ("Prepared for: <team>").
        output_path: If provided, also writes the PDF to disk.

    Returns:
        PDF as bytes.

    Raises:
        pydantic.ValidationError if the report dict doesn't match the schema.
    """
    validated = ScoutingReport.model_validate(report)
    validated_frames = [FrameRef.model_validate(f) for f in (frames or [])]

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("report.html.j2")
    html_string = template.render(
        report=validated.model_dump(),
        frames=[f.model_dump() for f in validated_frames],
        prepared_for=prepared_for,
        generated_date=date.today().strftime("%B %d, %Y"),
        position_labels=POSITION_LABELS,
    )

    pdf_bytes = HTML(string=html_string, base_url=str(TEMPLATE_DIR)).write_pdf()

    if output_path is not None:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(pdf_bytes)

    return pdf_bytes


def suggested_filename(report: dict) -> str:
    """
    Build a download filename from the report's team and today's date.

    Example: "scouting-report-red-gold-westfield-high-20260518.pdf"
    """
    team = report.get("team_identified", "opponent")
    slug = re.sub(r"[^a-z0-9]+", "-", team.lower()).strip("-") or "opponent"
    today = date.today().strftime("%Y%m%d")
    return f"scouting-report-{slug}-{today}.pdf"


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

_MOCK_REPORT = {
    "team_identified": "Red & Gold — Westfield High",
    "game_context": (
        "Conference matchup, Week 7 of regular season. Film captured from "
        "press-box angle; ~38 minutes of game action."
    ),
    "overall_assessment": {
        "strengths": [
            "Disciplined offensive line — consistently winning gap-control battles inside.",
            "Aggressive press-man coverage from corners on outside receivers.",
            "Strong middle-of-the-field pursuit by both inside linebackers.",
            "Reliable kicking game; placekicker hit 4-of-5 attempts inside 40 yards on film.",
        ],
        "weaknesses": [
            "Free safety frequently late to rotate on play-action; vulnerable to deep crossers.",
            "Backup right tackle gets beat by inside counter moves on long-yardage downs.",
            "Linebackers bite hard on counter — backside lane is open for cutback runs.",
            "Punt coverage breaks contain when the ball is kicked outside the numbers.",
        ],
        "tendencies": [
            "Heavy run on 1st-and-10 from their own territory (~72% of snaps on film).",
            "On 3rd-and-medium, defense shows two-high safeties and rotates to single-high pre-snap roughly half the time.",
            "Trips formations skew toward bubble screen on the field side.",
            "QB sneaks heavily on 3rd-and-1 — strong-side A-gap.",
        ],
    },
    "offense": {
        "scheme": (
            "Inside-zone power running scheme out of 11- and 12-personnel, with play-action "
            "vertical concepts off the wide zone. Lots of pre-snap motion to identify coverage."
        ),
        "how_to_beat": [
            "Win first down — force them off-schedule into 2nd-and-long where they become predictable.",
            "Bracket the X receiver on early downs; he's the QB's first read on 60%+ of dropbacks.",
            "Stunt the 3-tech and Mike linebacker on passing downs — center struggles with combination blocks against twists.",
            "Don't bite on play-action; force the QB to win with his arm on intermediate throws.",
        ],
        "positions": {
            "quarterback": {
                "observations": (
                    "Right-handed pocket passer, comfortable in rhythm. Eyes lock on first read; "
                    "doesn't reset feet on second-read throws. Athletic enough to escape pressure but rarely "
                    "scrambles by design. Throwing motion is over-the-top — slight delivery wind-up."
                ),
                "exploit": (
                    "Disguise coverages post-snap — late safety rotation forces him into hold-and-hope "
                    "throws. Use a spy on 3rd-and-long to take away the scramble outlet and force a "
                    "checkdown short of the sticks."
                ),
            },
            "running_backs": {
                "observations": (
                    "Two-back rotation. RB1 is a one-cut downhill runner with strong contact balance. "
                    "RB2 is the passing-down back, used heavily on swing routes and screens out of empty."
                ),
                "exploit": (
                    "Set the edge with the strong-side OLB and force RB1 inside; the front-side double-teams "
                    "lose leverage when the run is forced laterally. On 3rd downs with RB2 in, match a "
                    "linebacker over him in man — they have no answer for a physical mismatch."
                ),
            },
            "offensive_line": {
                "observations": (
                    "Left guard (#65) is their best player — wins almost every 1-on-1 against interior "
                    "defenders. Right tackle (#74) is the weakest link; struggles with speed off the edge."
                ),
                "exploit": (
                    "Stunt and twist the interior; #65 can't pass off games cleanly. Bring your best edge "
                    "rusher against #74 on 3rd downs and let him win with a speed-to-power rush."
                ),
            },
            "receivers_te": {
                "observations": (
                    "X-receiver is the alpha — physical, wins jump balls. Tight end works the seam and "
                    "intermediate middle. Slot receiver gets a lot of motion but mostly as a decoy."
                ),
                "exploit": (
                    "Press the X aggressively at the line; he's slower out of his break than off the snap. "
                    "Bracket the TE on 3rd downs with a robber in the hole — that's the conversion route."
                ),
            },
        },
    },
    "defense": {
        "scheme": (
            "Base 4-3 over with a single-high safety on most early downs. Mix in cover-2 and quarters "
            "on passing downs. Defensive coordinator is aggressive — frequently brings the Sam linebacker on blitzes."
        ),
        "how_to_beat": [
            "Attack the seams on early downs against single-high — both safeties are last to react.",
            "Run the football right at them; they're undersized inside and tackle with poor technique.",
            "Use max protect on 3rd-and-long; they bring extra pressure roughly half the time.",
            "Beat the press corners with stacked releases and rub concepts — they don't switch effectively.",
        ],
        "positions": {
            "defensive_line": {
                "observations": (
                    "3-tech DT is their best pass rusher — gets off the ball cleanly and uses hands well. "
                    "Edge defenders are average; both prefer to bull-rush. Nose tackle is run-stuffer only."
                ),
                "exploit": (
                    "Double-team the 3-tech on passing downs and let one tackle block down on him to free "
                    "the guard for a pull. Run zone read away from the boundary edge — he's an upfield rusher "
                    "who'll take himself out of the play."
                ),
            },
            "linebackers": {
                "observations": (
                    "Mike linebacker is their leading tackler — fast trigger, but undisciplined eyes. Will "
                    "bite on play-action and counter. Sam linebacker is the blitzer. Will linebacker is "
                    "responsible for flat coverage on passing downs."
                ),
                "exploit": (
                    "Play-action boots — Mike will fly downhill and vacate the middle. Counter trey works "
                    "all day; he flows hard to the front-side flow key. On 3rd downs, run RPOs into the "
                    "Sam's vacated zone when he blitzes."
                ),
            },
            "secondary": {
                "observations": (
                    "Corners play press-man on outside receivers. Free safety is their weak link — late to "
                    "rotate, takes poor angles. Strong safety is a downhill run defender, less comfortable in coverage."
                ),
                "exploit": (
                    "Deep posts and crossers behind the rotated single-high safety. Get the strong safety in "
                    "space against your slot receiver — that's a mismatch you win."
                ),
            },
        },
    },
    "special_teams": {
        "kicking_game": {
            "observations": (
                "Placekicker is reliable inside 40 (4-of-5 on film), shaky from 40+. Punter has good "
                "hang time but inconsistent placement — frequently kicks to the middle of the field."
            ),
            "exploit": (
                "Force them into 40+ FG attempts on the windward end. On punts, set the return up the "
                "middle — he'll give you the gap."
            ),
        },
        "return_game": {
            "observations": (
                "Kick returner is dangerous — averaged 28 yards per return on film, two returns past midfield. "
                "Punt returner is more cautious; fair-catches anything inside the 10."
            ),
            "exploit": (
                "Squib or pooch kick on kickoffs to keep it out of the returner's hands. Punt with hang time "
                "and trust the coverage."
            ),
        },
        "coverage_units": {
            "observations": (
                "Kick coverage is disciplined — they stay in lanes well. Punt coverage breaks contain when "
                "the ball is kicked outside the numbers; gunners run themselves out of the play."
            ),
            "exploit": (
                "Return punts to the boundary side; the gunners over-pursue and create a clear lane."
            ),
        },
    },
    "top_5_keys_to_victory": [
        "Win on 1st down — force them into 2nd-and-long where their offense becomes predictable.",
        "Press the X receiver and bracket the tight end on 3rd downs — those are their two conversion threats.",
        "Run counter trey and play-action boots to exploit the Mike linebacker's aggressive flow.",
        "Attack the free safety vertically — deep posts and crossers behind the single-high rotation.",
        "Take the football out of the kick returner's hands; squib or pooch every kickoff.",
    ],
}


def _smoke_test():
    """Generate `smoke-test.pdf` using the mock report above."""
    out = Path(__file__).parent / "smoke-test.pdf"
    render_report(
        report=_MOCK_REPORT,
        prepared_for="Lincoln High School Football",
        output_path=out,
    )
    print(f"Wrote {out}")
    print(f"Suggested filename: {suggested_filename(_MOCK_REPORT)}")


if __name__ == "__main__":
    _smoke_test()
