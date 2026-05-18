# Football Scout — AI Game Film Analysis

Upload a football game (YouTube link or video file) and get a downloadable PDF scouting report with position-by-position recommendations on how to beat the opponent.

The report covers offense, defense, and special teams, plus a "Top 5 Keys to Victory" hero section and an appendix of reference frames from the film.

---

## Quickstart

### Prereqs

- Python 3.11+
- Node 20+ (for the frontend)
- `ffmpeg` on PATH (`brew install ffmpeg` or `apt install ffmpeg`)
- WeasyPrint system dependencies — see [WeasyPrint install docs](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html). On macOS: `brew install pango`. On Ubuntu: `apt install libpango-1.0-0 libpangoft2-1.0-0`.
- An Anthropic API key

### Setup

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # then add ANTHROPIC_API_KEY

# Frontend
cd ../frontend
npm install
```

### Run

```bash
# Terminal 1
cd backend && uvicorn main:app --reload --port 8000

# Terminal 2
cd frontend && npm run dev
```

Open http://localhost:5173.

### Smoke-test the PDF renderer in isolation

```bash
cd backend
python pdf_renderer.py
open smoke-test.pdf  # macOS — or xdg-open on Linux
```

This writes a `smoke-test.pdf` using mock report data so you can verify the template before wiring up the full pipeline.

---

## Architecture

```
┌──────────┐   ┌──────────┐   ┌────────────┐   ┌──────────┐
│ Frontend │──▶│ FastAPI  │──▶│   yt-dlp   │   │  Claude  │
│  (React) │   │   API    │   │  / upload  │   │   API    │
└──────────┘   └────┬─────┘   └─────┬──────┘   └────┬─────┘
                    │               ▼               ▲
                    │         ┌──────────┐          │
                    │         │  ffmpeg  │          │
                    │         │  frames  │──────────┘
                    │         └────┬─────┘
                    │              ▼
                    │         ┌──────────┐    ┌──────────────┐
                    └────────▶│  Claude  │───▶│  WeasyPrint  │──▶ PDF
                              │ analysis │    │  HTML+CSS    │
                              └──────────┘    └──────────────┘
```

### Pipeline stages

| Stage | What happens |
|---|---|
| **Downloading** | If YouTube: `yt-dlp` pulls the video (capped at 30 min, 720p). If upload: file saved to `uploads/`. |
| **Extracting** | `ffmpeg` samples 1 frame every 3–5 seconds plus keyframes. Output to `frames/{job_id}/`. |
| **Analyzing** | Frames sent to Claude vision in batches of 15–20. Each batch returns partial observations. A final synthesis call aggregates into the canonical JSON schema. |
| **Rendering** | `pdf_renderer.render_report()` uses Jinja2 + WeasyPrint to produce the PDF. Saved to `reports/{job_id}.pdf`. |

### Why two-stage analysis (batch → synthesize)?

Sending all frames in one call hits context limits and produces shallow observations. Batching forces Claude to focus on smaller chunks of footage, then a final synthesis call reconciles findings into the structured report. This also makes failures recoverable — if one batch errors, the others still produce useful observations.

---

## File layout

```
backend/
  main.py                 # FastAPI app, endpoints, job queue
  pipeline.py             # Orchestration: download → frames → analyze → render
  claude_client.py        # Anthropic API wrapper, batching, synthesis call
  pdf_renderer.py         # Jinja2 + WeasyPrint renderer (see below)
  templates/
    report.html.j2        # Report template
    report.css            # Print stylesheet (paged media)
    fonts/                # Self-hosted Merriweather + Inter TTFs
  uploads/                # User-uploaded videos (gitignored)
  frames/                 # Extracted frames per job (gitignored)
  reports/                # Generated PDFs + raw JSON (gitignored)
  requirements.txt
  .env.example
frontend/
  src/
    App.tsx               # Upload page + progress + download screen
    components/
      UploadTabs.tsx      # YouTube link vs file upload
      ProgressBar.tsx     # Stage indicator polled from /api/jobs/:id
      ReportPreview.tsx   # Embedded <iframe> PDF preview
  package.json
README.md
```

---

## API reference

### `POST /api/analyze`

Start an analysis job.

**Request (YouTube):** `multipart/form-data` with field `youtube_url`.

**Request (file upload):** `multipart/form-data` with field `video`.

Both accept an optional `prepared_for` field for the cover page.

**Response:**
```json
{ "job_id": "abc123" }
```

### `GET /api/jobs/{job_id}`

Poll job status.

**Response:**
```json
{
  "status": "downloading" | "extracting" | "analyzing" | "synthesizing" | "rendering" | "complete" | "failed",
  "progress": 0-100,
  "pdf_url": "/api/reports/abc123.pdf" | null,
  "pdf_filename": "scouting-report-...pdf" | null,
  "error": "..." | null
}
```

### `GET /api/reports/{job_id}.pdf`

Serves the generated PDF with `Content-Disposition: attachment; filename="scouting-report-{slug}-{date}.pdf"`.

---

## The PDF renderer

`pdf_renderer.py` is decoupled from the rest of the pipeline. Given a valid report dict, it produces a PDF — that's it.

```python
from pdf_renderer import render_report, suggested_filename

pdf_bytes = render_report(
    report=report_dict,          # validated JSON from Claude
    frames=[                     # optional appendix frames
        {"path": "/abs/path/to/frame.jpg", "timestamp": "12:34", "caption": "..."},
    ],
    prepared_for="Lincoln HS Football",  # optional cover-page line
    output_path=Path("out.pdf"),         # optional, also returns bytes
)
filename = suggested_filename(report_dict)
# → "scouting-report-red-gold-westfield-high-20260518.pdf"
```

### Report schema (required input)

```python
{
  "team_identified": str,
  "game_context": str,
  "overall_assessment": {
    "strengths": [str, ...],
    "weaknesses": [str, ...],
    "tendencies": [str, ...],
  },
  "offense": {
    "scheme": str,
    "how_to_beat": [str, ...],
    "positions": {
      "quarterback":     {"observations": str, "exploit": str},
      "running_backs":   {"observations": str, "exploit": str},
      "offensive_line":  {"observations": str, "exploit": str},
      "receivers_te":    {"observations": str, "exploit": str},
    },
  },
  "defense": {
    "scheme": str,
    "how_to_beat": [str, ...],
    "positions": {
      "defensive_line": {"observations": str, "exploit": str},
      "linebackers":    {"observations": str, "exploit": str},
      "secondary":      {"observations": str, "exploit": str},
    },
  },
  "special_teams": {
    "kicking_game":   {"observations": str, "exploit": str},
    "return_game":    {"observations": str, "exploit": str},
    "coverage_units": {"observations": str, "exploit": str},
  },
  "top_5_keys_to_victory": [str, str, str, str, str],
}
```

Validate the JSON returned from Claude against this shape before calling the renderer — a missing key blows up the template. A `pydantic` model is the cleanest way; see `claude_client.py`.

### Customizing the PDF look

Everything visual lives in `templates/report.css`. Key design tokens at the top:

```css
:root {
  --navy: #0B2545;     /* primary brand color, section headers */
  --red:  #C8102E;     /* accent, "exploit" callouts */
  --bone: #FBF9F4;     /* page-warm white on cover */
  --serif: 'Merriweather', Georgia, serif;
  --sans:  'Inter', -apple-system, sans-serif;
}
```

Swap fonts by replacing TTFs in `templates/fonts/` and updating the `@font-face` declarations at the top of the CSS. Change the team's brand colors by editing `--navy` and `--red`.

Page structure is driven by `@page` rules with paged-media CSS — **the CSS will not render correctly in a browser**, only in WeasyPrint. To preview, run the smoke test and open the PDF.

---

## Important caveats

**Footage rights.** Only analyze video you have the right to use — your own recordings, Hudl exports, or public-domain film. YouTube's terms restrict downloading content you don't own; we don't bypass that, we just take the URL you give us.

**Camera angle determines quality.** Broadcast angles miss most of what coaches care about: safety alignment, backside coverage, off-ball linebacker depth. All-22 / coach's film produces dramatically better analysis. The PDF includes a footer disclaimer reminding the reader of this.

**This is AI-generated, not expert film study.** The output is a starting point for a coaching staff, not a replacement for one. Treat the recommendations as hypotheses to verify against your own film review.

**API cost.** A 20-minute video sampled at one frame every 4 seconds produces ~300 frames. At batches of 15–20, that's ~15–20 vision calls plus a synthesis call. Budget accordingly and rate-limit production users.

---

## Roadmap

Stretch goals from the original spec that aren't built yet:

- [ ] Timestamp links in the PDF that jump to the source video
- [ ] Auto-generated formation diagram on the offense/defense pages
- [ ] Re-render the PDF with a different color scheme without re-analyzing
- [ ] Side-by-side comparison of two opponents

---

## License

MIT for the code in this repo. Footage rights are entirely your responsibility.
