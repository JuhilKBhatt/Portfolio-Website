# Portfolio Website

A full-stack portfolio website built with a React + Vite frontend and a Python Flask backend API. 

## Tech Stack

- **Frontend:** React, Vite, React Router, Ant Design
- **Backend:** Python, Flask, Flask-Caching, Flask-Limiter
- **Cloud & Serverless:** AWS (API Gateway & Lambda for contact form), Docker, Nginx, Gunicorn
- **Security:** In-memory rate limiting (Flask-Limiter), authenticated cache invalidation, input sanitization, HTTP security headers (HSTS, hardened CSP without `'unsafe-inline'` in `script-src`, COOP, CORP, X-Content-Type-Options, X-Frame-Options), real HTTP 404s on unknown routes, dotfile blocking, RFC 9116 `/.well-known/security.txt`, URL scheme validation against stored XSS, version-controlled hardened AWS Lambda contact handler (`aws-lambda/contact_handler.py`), and unprivileged non-root containers.
- **Performance:** Optimized WebP hero assets (>99% compression), Cloudinary dynamic resizing (`f_auto,q_auto`), lazy loading, Google Fonts non-blocking swap, Gzip compression, and HTTP caching headers.

---

## 🐳 Docker Setup

The project provides dedicated Docker Compose configurations for development and production environments.

**Prerequisites:** [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/)

### Local Development (`compose.dev.yml`)
Enables live file syncing and hot module reloading (HMR) without needing to rebuild containers on code changes.
- **Frontend (Vite dev server):** [http://localhost:5173](http://localhost:5173)
- **Backend API (Flask / Gunicorn with `--reload`):** [http://localhost:5001](http://localhost:5001)

```bash
# Start development environment
docker compose -f compose.dev.yml up --build

# Stop development environment
docker compose -f compose.dev.yml down
```

### Production (`compose.prod.yml`)
Builds optimized production assets, serves frontend statically via Nginx reverse proxy with gzip compression and Cloudflare caching headers, and runs production Gunicorn WSGI backend.
- **Frontend & Proxied API (Nginx):** [http://localhost:3000](http://localhost:3000)
- **Backend API (Direct loopback):** [http://127.0.0.1:5001](http://127.0.0.1:5001)

```bash
# Start production environment
docker compose -f compose.prod.yml up -d --build

# Stop production environment
docker compose -f compose.prod.yml down
```

---

## 🛠️ Manual Development Setup

If you prefer to run the application locally without Docker, follow the steps below.

### 1. Backend (Flask Server)

**Prerequisites:** Python 3.10+

Open a terminal and navigate to the `flask-server` directory:
```bash
cd flask-server
```

Create and activate a virtual environment:
```bash
# Mac/Linux
python3 -m venv venv
source venv/bin/activate

# Windows
python -m venv venv
venv\Scripts\activate
```

Install the required Python packages:
```bash
pip install -r requirements.txt
```

Set up Environment Variables (create a `.env` file in the `flask-server` directory):
```env
FLASK_DEBUG=1
GITHUB_TOKEN=your_github_personal_access_token
```

Run the development server:
```bash
flask run --port=5001
```

Run the backend tests:
```bash
pip install -r requirements-dev.txt
pytest
```

**Backend layout:**
```
flask-server/
├── app.py                  # Entrypoint (gunicorn app:app) → create_app()
├── portfolio_api/
│   ├── __init__.py         # App factory: config, extensions, blueprints, 429 handler
│   ├── config.py           # All env-driven settings
│   ├── extensions.py       # cache, cors, limiter singletons
│   ├── routes/             # HTTP layer (Blueprints)
│   │   ├── health.py       # /api/ping
│   │   └── github.py       # /api/github/<user>/repos, /stats, /refresh
│   └── services/
│       └── github.py       # GitHub API calls (no Flask code)
└── tests/                  # pytest suite (excluded from Docker image)
```
New endpoints: add a Blueprint in `routes/`, put external-API logic in `services/`, register it in `portfolio_api/__init__.py`.

### 2. Frontend (React + Vite)

**Prerequisites:** Node.js 18+

Open a new terminal and navigate to the `client` directory:
```bash
cd client
```

Install the Node dependencies:
```bash
npm install
```

Configure Environment Variables:
The client uses `.env.local` for development. Ensure it has the correct API URLs:
```env
VITE_FLASK_API_URL=http://127.0.0.1:5001
VITE_CONTACT_API_URL=https://your-api-id.execute-api.your-region.amazonaws.com/default/PortfolioWebsiteContactForm
```

Start the Vite development server:
```bash
npm run dev
```
The frontend will be available at [http://localhost:5173](http://localhost:5173) (or the port specified by Vite).

---

## 📦 Building for Production (Manual)

To build the frontend for production manually:

```bash
cd client
npm run build
```
This generates a `dist` folder which can be hosted on GitHub Pages, Vercel, Netlify, or served statically using Nginx.

---

## 📊 Tech Stack & Radar Graph Architecture

The portfolio dynamically visualizes hands-on experience via an interactive SVG Radar Graph (`RadarGraph.jsx`).

### `PortfolioWebsiteInfo.json` Schema
Repositories can define their technical capabilities using the categorized `techStack` object:

```json
{
  "title": "Portfolio Website",
  "description": "A full-stack personal portfolio website showcasing my projects, skills, and experience...",
  "techStack": {
    "Frontend": ["React", "Vite", "CSS", "Ant Design"],
    "Backend": ["Python", "Flask", "Gunicorn"],
    "AI": ["Gemini API", "Claude API"],
    "DevSecOps": ["Docker", "Nginx", "Cloudflare", "AWS", "Cloudinary", "GitHub Actions"],
    "Test Automation": ["Pytest"]
  },
  "liveDemo": "https://juhilkbhatt.github.io/Portfolio-Website/",
  "images": [ ... ],
  "Priority": 1,
  "category": "Full Stack",
  "type": "Solo",
  "version": "Prod",
  "versionNumber": "1.0.0",
  "Visibilty": true
}
```

### Components & Pipelines
- **`RadarGraph.jsx`:** Modular SVG-based radar chart rendering an Overview of all 5 disciplines as well as dedicated per-category drill-down radar charts. Features dynamic axis recalculation, interactive category filter tabs, concentric grid levels, vertex glow effects, and a companion breakdown panel with project badges and tool associations.
- **`useTechStack.js`:** React hook that aggregates categorized tools and projects across all ingested repositories, tracking which projects use each tool and discipline, with canonical naming and case-insensitive deduplication.
- **`ProjectCard.jsx` & Projects Lazy Loading (`projects.jsx`, `projects.css`):** Vertical cyberpunk project showcase card supporting both new `techStack` category objects and legacy `language` arrays. Features a top media container (16:9 aspect ratio, dotless multi-screenshot carousel with native lazy `<img>` slides opening a controlled `Image.PreviewGroup` driven by an explicit `items` list (1600px Cloudinary previews) that pauses autoplay while open), overlaid category badge (`01 // <CATEGORY>` derived from `PortfolioWebsiteInfo.json` or type) and deployment status pills (`• vProd`, `• vBeta`, `• vAlpha`), title row with semantic version pills (`vX.Y.Z`), `ENGINEERED HIGHLIGHTS` with chevron bullets (`>`), categorized tech pills with neon accents, three-action footer row (`Live Website`, `Source Code`, `Video Demo`), zero-CLS skeleton component (`ProjectCard.Skeleton`), and a multi-tiered lazy loading pipeline: progressive batching (`BATCH_SIZE = 6`) with `IntersectionObserver` scroll sentinel and "Deploy All" bypass, component-level in-view carousel mounting (deferring offscreen slick-carousel instances), autoplay pausing when out of view, and native browser `content-visibility: auto` with `contain-intrinsic-size`.
- **`CompactCard.jsx`:** Callable, dynamically generated component showcasing projects and arbitrary technical data with terminal/cyberpunk styling, dynamic tag formatting (`PROJ-<repoId> // <CATEGORY>` using real GitHub repository IDs), status badge variants (`Prod`, `Beta`, `Alpha`) styled via `getBadgeClass`, adjacent version number pills (`vX.Y.Z` derived from `PortfolioWebsiteInfo.json`), tag pills, bottom baseline alignment, zero-CLS skeleton states (`CompactCard.Skeleton`), and responsive grid layout (`CompactCard.Grid`).
- **`DispatchContactForm.jsx`:** Callable, dynamic terminal/cyberpunk outreach form (`sys/dispatch_outreach.sh`) with macOS window controls, end-to-end encryption pill badge, recruiter intake fields (name, company, email, opportunity type, compensation band, message/JD URL), deterministic delivery callout banner, and direct routing through AWS API Gateway / Lambda serverless pipeline (`VITE_CONTACT_API_URL`).
- **`RouteProgressBar.jsx`:** Route navigation loader displaying a glowing neon-orange laser progress bar (GitHub/YouTube/Linear style) across the viewport top and triggering smooth page content fade-in transitions (`pageTransitionFadeIn`) with scroll-to-top on every route change.
- **Routing & Crawler Discoverability (`App.jsx`, `main.jsx`, `nginx.conf`, `public/`):** Client-side routing uses React Router `BrowserRouter` with clean path URLs (`/projects`, `/experience`, `/education`, `/contact`, plus `/work` → `/experience` redirect). Legacy `HashRouter` URLs (`/#/path`) are rewritten to clean paths via `window.history.replaceState` in `main.jsx`. Nginx serves HTTP `200` for known SPA routes, real HTTP `404` for unknown paths via `/__spa_404` (rendering the themed React 404 view), blocks dotfiles except `/.well-known/`, and serves `/.well-known/security.txt`, `robots.txt`, and `sitemap.xml`. A `<noscript>` bio and navigation block in `index.html` supports non-JS crawlers. Google AdSense has been removed so `script-src` no longer allows `'unsafe-inline'`.
- **`PageTitle.jsx`:** Modular, unified primary page heading component (`<h1>`) styled with cyberpunk/terminal aesthetics. Features eyebrow category tags (`// <TAG>`), descriptive subtitles, metadata status badges, optional action links/buttons, alignment controls (`left` | `center`), and a responsive neon-orange gradient divider bar across all primary sub-pages (`/projects`, `/contact`, `/education`, `/tech-stack`, `/experience`).
- **Education Architecture (`education.jsx`, `educationPage.css`):** Dual-column cyberpunk/terminal architecture on `/education` loaded completely and dynamically from `/data/educationData.json`. Left column houses `vault://academic-credentials` (macOS window controls, verified archive status badge, credential selector tabs sorted per institution `id` [`uts`, `ynu`, `aphs`], document stage with high-res lightbox preview, quick-switch pills for multi-certificate nodes, verified academic status banner, and PDF download triggers). Right column provides an interactive Scholastic Chronology vertical timeline connecting institution nodes mapped from `educationData.json` with status markers, programmatic node counts (`{educationData.length} NODES RECORDED`), highlighted coursework, secondary rank badges, and procedural navigation buttons (`VIEW 1 CERTIFICATE ->`, `VIEW 2 CERTIFICATES ->`, `VIEW 10 AWARDS ->`) that link 1:1 to the corresponding vault tab per institution `id`.
- **Work Experience Architecture (`experience.jsx`, `workPage.css`, `extractWorkData.js`):** Responsive cyberpunk career timeline on `/experience` (with `/work` legacy redirect) loaded completely and dynamically from `/data/workData.json`. Features a top bracketed milestone filter bar (`FILTER: [ All Milestones ] [ <Company> ]`), an interactive multi-stop vertical connector gradient rail linking career nodes, dual-ring glowing neon node anchors (`--node-color`), dark cyberpunk cards with operational status pills (`• Active Dispatch` / `Concluded Service`), location badges, formatted date spans (`formatWorkDatePill`), calculated tenure durations (`calculateWorkDuration`), customizable bullet icon markers (vector SVG chevrons `>` or code brackets `<>`), bold metric text highlighting (`<strong>`), and hashtag skill pills (`#react`, `#python`, etc.). Forward and backward compatible for future roles added to `workData.json`.
