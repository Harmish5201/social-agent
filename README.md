# Social Agent

> **Showcase note:** This is a sanitized version of a live internal tool. Client PDFs, brand logos, generated outputs, hosting paths, and real credentials were removed before publishing. The web UI and generated social copy are in German (`de`).

A PHP + Python web app that turns magazine PDFs and article URLs into reviewed social media posts and branded graphics, then sends them to SocialBu.

## What was the main goal of the project?

The editorial team had long-form articles sitting in magazine PDFs and on the website, and turning one article into posts for several social networks meant rewriting copy by hand, checking tone and grammar, picking or designing visuals in different aspect ratios, and copying everything into a scheduler.

I wanted a single workflow where you drop in an article once, branch out into copy and visuals side by side, review every piece yourself before anything leaves the app, and push the approved drafts straight into SocialBu.

## For what domain / company was it built?

I built this as a working student (*Werkstudent*) at **Landsiedel NLP Training** (`world-of-nlp.org`) in the NLP and personal development domain. All company names, real PDFs, logos, and personal names have been stripped or turned into environment settings so the repository can be reused cleanly.

The domain logic itself stays intact: formal "Sie" detection and automatic capitalized "Du/Dich/Dir/Dein" enforcement, claim-caution separation for psychology/NLP topics, and rules keeping public magazine CTAs pointed at the full free article.

## Screenshots

![Login screen](docs/screenshots/01-login.png)

![Flowchart canvas with both branches open](docs/screenshots/02-canvas-overview.png)

![Channel draft editor and visual format picker](docs/screenshots/03-channel-draft-qa.png)

## How I did it

Instead of putting everything in a multi-page dashboard, the frontend is a single pan-and-zoom canvas (`index.php` + `assets/app.js` + `assets/style.css`) with SVG arrows connecting each step. You start in the center, pick a source, and the flow splits into two branches before merging back at the publishing queue.

On the backend, PHP handles authentication, CSRF checks, file uploads, private image serving, and spawns a unified Python CLI (`_private/cli.py`) via `proc_open`. All runtime folders live under `_private/`, which is blocked from direct web access by `_private/.htaccess`.

Here is how the pieces fit together:

- **Source intake (`source_intake.py`)**: Scans magazine PDFs for article segments and page ranges using PyMuPDF + Gemini, then renders page previews lazily one page at a time to stay light on memory. URLs and remote PDFs go through BeautifulSoup / `pypdf` into the same normalized `SourceRecord`.
- **Text branch (`content_engine.py`)**: Runs a Researcher step to separate facts, model descriptions, author experience, and cautions, builds a channel-neutral Content Core, and adapts it for 7 channels (`linkedin_public`, `facebook_public`, `instagram`, `xing_personal`, `x_twitter`, `threads`, `reddit`). A Proofreader runs deterministic regex checks (`_private/evals/run_regression.py`) plus a line-by-line German grammar pass with one-click replacements.
- **Visual branch (`knowledge_engine.py`, `visual_engine/`)**: Scans the source for standalone learning topics (or extracts a custom topic you type in) and renders fast deterministic preview cards across 5 formats (`1:1`, `4:5`, `2:3`, `16:9`, `9:16`). Once you approve a topic's text, an Art Director picks a renderer (`HYBRID`, `AI_IMAGE`, `INFOGRAPHIC`, `DETERMINISTIC_LAYOUT`, or `ASSET_COMPOSE`). Backgrounds generated with Gemini are strictly text-free; Pillow composites crisp typography and the real logo file into the footer at 2x supersampling before downscaling.
- **Visual QA & revisions**: Stage 1 checks dimensions, safe areas, text overflow, minimum font size, and logo distortion deterministically. Stage 2 sends the rendered PNG to a Gemini Vision model with a 9-dimension rubric (18 points max) and can trigger up to 2 automatic revisions before handing it back to you.
- **Feedback memory**: Clicking "Mehr", "Weniger", or "Ändern" appends examples and style rules to JSON logs under `_private/data/` so later generations pull them into their prompts.
- **Publishing (`socialbu_client.py`)**: Lists connected SocialBu accounts, sanitizes per-channel options (LinkedIn polls, Instagram collaborators/reels, Threads reply controls, X threaded replies, Reddit title/flair), uploads images as base64 data URLs, and submits as draft, scheduled post, or immediate publish. XING stays manual with a clipboard copy button.

## What tools did I use and why?

| Tool | Role | Why |
| --- | --- | --- |
| PHP 8+ (stdlib) | Auth, API bridge, uploads, private media serving | Fits directly onto standard shared web hosting without running a separate backend daemon |
| Vanilla JS + CSS | Flowchart canvas UI | No build step, fast load, easy to deploy straight onto shared hosting |
| Python 3.11+ | AI orchestration, PDF parsing, image rendering | Strong ecosystem for PDFs, image compositing, and JSON Schema validation |
| Google Gemini (`google-genai`) | Text extraction, copywriting, Vision QA, background images | One SDK covers structured JSON generation, image evaluation, and multi-aspect image generation |
| Pillow (`PIL`) | 2x-supersampled card & overlay rendering | Keeps typography and brand logos sharp instead of letting an image model hallucinate text |
| PyMuPDF & `pypdf` | Local PDF segmentation, page rendering, remote PDF text | Low-memory single-page rendering plus lightweight remote PDF extraction |
| BeautifulSoup4 | Web article scraping | Pulls structured heading/paragraph sections while stripping nav, footer, and script tags |
| `jsonschema` | Draft 2020-12 contract validation | Catches malformed topic records, visual briefs, and QA reports before rendering |
| SocialBu REST API | Multi-channel scheduling & publishing | Single API endpoint for Facebook, Instagram, LinkedIn, X, Threads, and Reddit |

## How to use / copy the project

### Requirements

- PHP 8.0+ with `session` and `proc_open` enabled (Apache recommended so `_private/.htaccess` is respected)
- Python 3.11+
- Google Gemini API key
- SocialBu API key (optional if you only want to draft copy and generate graphics)

### Setup

1. Clone the repository into your web server's document root.
2. Copy `.env.example` to `.env` in the project root and fill in `APP_PASSWORD`, `GEMINI_API_KEY`, `SOCIALBU_API_KEY`, and your `BRAND_*` variables.
3. Create a Python virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
   If your venv lives somewhere else, set `PYTHON_BIN` in `.env`.
4. Add your own brand logo PNG at `_private/assets/brand_logo.png` (or adjust `BRAND_LOGO_FILE` in `.env` and `logo.asset` in `_private/config/brand_profile.json`). The included fonts in `_private/fonts/` are Open Sans `.ttf` files used by Pillow.
5. Make sure the web server user can write to these runtime directories:
   - `_private/custom_uploads/`
   - `_private/source_pdfs/` and `_private/source_pdfs/extracted_visuals/`
   - `_private/data/` (`batches/`, `cache/`, `renders/`)
   - `_private/output/`
6. Optionally drop magazine PDFs into `_private/source_pdfs/` so they show up in Step 1.
7. Open the app in your browser, log in with `APP_USER` / `APP_PASSWORD`, and run through a URL or PDF source.

### Running the deterministic regression checker

```bash
python _private/evals/run_regression.py --candidate path/to/drafts.json
```

### Security notes

- `_private/.htaccess` denies direct HTTP access to `_private/`. On Nginx, add an equivalent `location ~ ^/_private/ { deny all; }` rule.
- Also block direct web access to `.env` in your server config.
- `auth.php` compares `APP_USER`, `APP_PASSWORD`, and CSRF tokens with `hash_equals()` and refuses login if `APP_PASSWORD` is empty or `CHANGE_ME`.

## Known limitations

- No database: batches, caches, and feedback logs are stored as flat JSON files, so it is built for a small internal team rather than concurrent multi-user traffic.
- `api.php` passes environment variables to Python with Unix shell syntax (`PYTHONIOENCODING=utf-8 SOCIAL_AGENT_ENV_PATH=...`), so Windows PHP hosts need a small adjustment around `proc_open`.
- All prompts, grammar checks, and UI labels are German-only in v1.
- The `pinterest_pin.schema.json` file still validates `2:3` (`1000x1500`) dimensions strictly; `knowledge_engine.py` relaxes that copy at runtime to support all 5 aspect ratios.
- SocialBu does not cover XING in this setup, so XING drafts are copied manually from Step 5.
