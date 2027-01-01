# Addendum B — Web GUI UX Vision, Visual System, Screens & Feature Catalog

- **Date:** 2027-01-01
- **Companion to:** `2027-01-01-web-gui-design.md` (technical contract), `2027-01-01-00-master-documentation-index.md`
- **Decision:** "mview" = a custom interactive **Three.js** viewport. The product is a **robotics agent mission-control / observability console**, not a marketing site.
- **Visual concept board (generated):** https://21st.dev/a/cec9aca7-f1fe-40f7-9af9-39c0eb19d26d
- **User-curated pick:** 21st component **Advanced Stats (id 19070)** — https://21st.dev/@uilayout.contact/components/advanced-stats (dense KPI/stat direction approved).

---

## 1. Audience and jobs-to-be-done

Primary user is the developer/researcher running RoboArm evaluations; secondary is a demo viewer (collaborator/interview). Jobs, in priority order:

1. **Diagnose a run fast:** what did the model see, what did it return, why was an action/claim rejected, where did the physics fail?
2. **Watch a live episode** without reading terminal logs or opening PyBullet/Coppelia.
3. **Replay and compare** episodes, models, seeds, scenarios, and (later) simulators.
4. **Run benchmarks** and read honest success/uncertainty metrics.
5. **Demo the system** in a way that looks deliberate and technically credible.

Design implication: **density and legibility of evidence beat decoration.** The 3D viewport and the real sensor images are the heroes; chrome is quiet. The "wow" comes from live robot state, X-ray sensor modes, and the agent trace — not gradients.

---

## 2. Design concept: "Machine-Vision Instrument Panel"

A precision instrument for a vision-guided robot arm. Visual language drawn from CAD/CAM viewports, machine-vision tools, oscilloscopes/telemetry, and modern developer consoles (Linear/Cursor/Rive/Manus), grounded in RoboArm's own data: the four cube colors, depth/segmentation buffers, coordinate readouts, and the pass/fail oracle.

**Spend boldness in exactly one place:** the central **live digital-twin viewport with RGB/Depth/Seg/Point-cloud X-ray modes, EE trajectory glow, and tolerance geometry**, paired with the **Decision X-ray** inspector. Everything else is disciplined, low-chrome, and information-dense. Remove one decorative element before shipping (Chanel rule).

### 2.1 Design tokens (CSS custom properties)

```
/* surfaces — cool blue-black, not neutral #000 */
--bg:        #0B0E14;   /* app background */
--bg-2:      #0A0D13;   /* icon rail */
--panel:     #11151F;   /* side panels */
--panel-2:   #141A28;   /* cards / timeline */
--raised:    #1A2234;   /* hover / active / inputs */
--line:      rgba(151,166,196,.14);
--line-2:    rgba(151,166,196,.24);

/* text */
--txt:       #E9EEF8;
--mut:       #9AA8C2;
--faint:     #61708E;

/* semantic — used consistently across 3D, charts, trace, timeline */
--sim:       #4C8DFF;   /* blue: simulator / control / EE path */
--agent:     #8B7CFF;   /* violet: model / agent decisions */
--ok:        #34D399;   /* verified / accepted / success */
--fail:      #F0524A;   /* rejected / failure / timeout */
--warn:      #F5B544;   /* retry / warning / in-progress */

/* object identity — EXACT values from roboarm/sim.py COLORS */
--cube-blue:   #1E50EB;  /* rgba(30,80,235) */
--cube-red:    #EB2D28;
--cube-green:  #1EC846;
--cube-yellow: #F0D219;

/* type */
--font-sans: "Inter Variable","Inter",ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
--font-mono: "JetBrains Mono",ui-monospace,"SF Mono",Menlo,Consolas,monospace;

/* radius / spacing / shadow */
--r-sm:8px; --r-md:11px; --r-lg:16px; --r-pill:999px;
--sp-1:4px; --sp-2:8px; --sp-3:12px; --sp-4:16px; --sp-5:24px;
--shadow-pop: 0 12px 30px rgba(0,0,0,.55);
--shadow-glow-blue: 0 0 18px rgba(76,141,255,.45);
```

Light theme (for printable/shareable reports and the settings/table surfaces): background `#F6F8FC`, panel `#FFFFFF`, raised `#EEF2F9`, line `rgba(20,32,60,.10)`, text `#101725`, muted `#51607A`; keep the same semantic hues (darken `--ok` to `#0E9F6E`, `--fail` to `#DC2626` for contrast on light). Emit both via `[data-theme="light"]`; the exported static report uses light by default, the live console dark.

### 2.2 Typography

- **UI sans:** Inter (or Geist Variable if vendored) — matches the Inspo category consensus (88% grotesk-sans; Inter appears in Sourcegraph/Dovetail references).
- **Data mono:** JetBrains Mono **only** for coordinates, body/handle IDs, latency, tokens, JSON, cm/m readouts, and the timeline clock. Do not set every label in mono (a common AI tell).
- Scale (desktop): app title 15/700; page title 22–26/750 tight tracking; section label 10.5–11/700 with `.12em` letter-spacing (true micro-labels only); body 13/400; data 12–13 mono; KPI numeral 24–28/700 mono with tabular figures.
- Sentence case for headings and buttons ("Run episode", "Decision X-ray"), not ALL-CAPS decorative eyebrows. Micro-caps are reserved for dense panel labels.
- Numerals use `font-variant-numeric: tabular-nums` so live counters don't shift layout.

### 2.3 Layout geometry (1440×900 primary; scales to 1280)

```
┌ TopBar 52px: brand · scenario · seed/var · backend/engine · model · spend · status · ⌘K ┐
├──────┬───────────────┬──────────────────────────────────────────────┬──────────────────┤
│ Rail │ Run/Scenario  │ KPI strip (5 stat cards)                      │ Inspector 360px  │
│ 56px │ list 200px    ├──────────────────────────────────────────────┤ tabs:            │
│ icons│ + New run     │ VIEWPORT (flex)                               │  Decision X-ray  │
│      │ 7 scenarios   │  camera-mode segmented control · view tools   │  Objects         │
│      │ status bars   │  3D scene + overlays + wrist PiP + readouts   │  Verification    │
│      │               ├──────────────────────────────────────────────┤  Model JSON      │
│      │               │ Timeline: transport · turn ticks · events     │                  │
└──────┴───────────────┴──────────────────────────────────────────────┴──────────────────┘
```

- 4/8 px spacing grid; panels separated by 1 px hairlines, not heavy shadows; one shadow language for floating layers (popover/PiP/command palette).
- Center column min-width ~560 px; below ~1100 px the right inspector becomes a slide-over drawer; below ~860 px the scenario list collapses to a dropdown and the viewport stacks above the feed (monitoring-first; control remains desktop).
- Provide a **density toggle** (compact 12 px / comfortable 13 px) persisted in localStorage.

### 2.4 Color semantics (use consistently everywhere)

| Meaning | Token | Used in |
|---|---|---|
| Simulator / control / EE path / physics | `--sim` blue | 3D trail, move actions, sim timing, camera frustum |
| Agent / model / inference | `--agent` violet | model events, prompt/response cards, inference timing |
| Success / verified / accepted | `--ok` green | oracle pass, success rings, accepted actions |
| Failure / rejected / timeout | `--fail` red | rejected chips, failed ticks, DNS/timeout category |
| Retry / warning / in-progress | `--warn` amber | retries, pending, degraded replay |
| Object identity | exact cube hex | swatches, 3D labels, seg legend, object rows |

Never use red/green as the **only** status channel — pair with icon + text.

### 2.5 Motion principles

- Motion answers an action: arm/object transforms tween between recorded keyframes (150–300 ms ease-out); timeline scrub updates immediately; panels expand/collapse 160 ms; command palette scales/fades 120 ms.
- One orchestrated first-load moment (viewport fade/scale from 0.995 + panels settle with a 40–80 ms stagger, once). Do not run fade-slide-up on every card.
- Live pulse only on genuinely live indicators (LIVE dot, active joint, grasp). Respect `prefers-reduced-motion: reduce` → disable tweens, pulses, particles; show final state instantly.
- The 3D render loop runs continuously only while the viewport is visible; pause when tab hidden; cap pixel ratio 2.

---

## 3. The signature screen: Mission Control

Detailed regions and content (the generated board visualizes this):

1. **Top bar:** logo + "RoboArm / Mission Control"; chips for scenario, seed/variation, backend+engine (PyBullet/Bullet or Coppelia/MuJoCo), model id with modality dot; spend/cap; LIVE status with turn counter; theme toggle; `⌘K`.
2. **Icon rail:** Dashboard, Episodes/Replay, Compare, Benchmark, Prompt Lab, Scenario Studio (later), Settings/Health. Active item gets blue tint + 3 px indicator bar.
3. **Run/scenario panel:** "New run" primary button; seven scenarios with color dot, object count, last success mini-bar; seed/variation/max-turns controls in a popover; backend/model selectors with paid badge.
4. **KPI strip (the user-picked Advanced Stats direction):** Verified success (n + Wilson), Requests, Retries, IK>2cm, Mean episode time — each with mono numeral, delta vs previous run, and a tiny sparkline. Clicking a KPI filters the episode list by that failure category.
5. **Viewport:**
   - Top-left segmented control: **3D · RGB · Depth · Seg ID · Point cloud** (3D is reconstructed geometry; the others are the real camera buffers).
   - Top-right tools: reset camera, top/workspace/wrist presets, orbit toggle, fullscreen, snapshot, record.
   - Bottom-left mono readout: EE xyz, IK residual vs 2 cm, sim time, engine.
   - Bottom-right **wrist PiP** (real auxiliary frame) with REC/live badge; click to enlarge.
   - Overlays toggle: goal ring (54,8 + 3 cm verify / 5 cm score), target tolerance sphere, EE trail, camera frustums, contact/force vectors, object labels, workspace grid.
6. **Timeline:** transport (reset/step-back/play/step-forward/step-to-end), turn ticks colored by outcome (ok/fail/current), current turn label, and an event chip row (`observe → model move → accepted → contact → verify`). Scrubbing selects a turn and updates viewport + inspector + camera frames.
7. **Inspector tabs:**
   - **Decision X-ray (default):** turn badge, model, latency/retries; syntax-highlighted request JSON (or the parsed action); action chip; acceptance; the exact validator rule and a "what would pass" hint.
   - **Objects:** rows with color swatch, name, `body/handle`, live cm xyz + height, held badge; click focuses the 3D object and highlights its segmentation.
   - **Verification:** the four oracle checks (released / at target / on table / stationary) with measured vs threshold values; final distance.
   - **Model I/O:** full system prompt, user text, images sent, raw response, token usage, attempt/error list (sanitized; no headers/keys).

---

## 4. Screen-by-screen specification

### 4.1 Live Mission Control (`/`)
Described above. Uses WebSocket state + frame URLs. Start/Stop/Pause/Step controls; manual action injector in a collapsible "Take over" strip (move xyz + gripper + send `done`), clearly labeled as operator actions, not model actions.

### 4.2 Episode Replay (`/runs/:run/episodes/:ep?turn=n`)
- Same layout as live but driven by the artifact reader; transport scrubs turns; play tweens between keyframes (label "interpolated" unless dense trajectories exist).
- **Rich replay** (new state events): full articulated robot + true object transforms + contacts.
- **Degraded replay** (existing artifacts): real RGB/depth/seg + perceived cm markers + event/action/model feed; robot shown as a static/ghost rig or hidden; a banner explains missing ground-truth transforms.
- Side panel: manifest (git rev, versions, modality, seed, timings), event list, artifact downloads (PNG/npz/JSONL/manifest/result).
- Deep-linkable turn + camera + mode so reports link to exact failures.

### 4.3 Compare / Race (`/compare?a=...&b=...`)
- Two synchronized viewports (or one split stage) with a shared timeline; paired seeds highlighted.
- Turn-by-turn action diff (same/different/rejected), dual verification cards, delta in object-to-goal distance and timing.
- Backend comparison mode: PyBullet vs Coppelia-Bullet vs Coppelia-MuJoCo for the same action trace (parity view) with pose/error overlays.
- This is both the best demo and the methodologically correct paired comparison.

### 4.4 Benchmark / Gallery (`/runs`)
- Run list (run id, date, model, backend/engine, scenarios, seeds, success, mean time, cost) with filters/search.
- **Episode filmstrip gallery:** card per episode with final RGB thumbnail, success ring, scenario/seed/model chips, failure-category chip; click opens replay.
- Analytics: scenario × model heatmap with Wilson intervals; failure-category bar/Sankey (timeout/DNS/IK/grasp/verification); latency histogram; request/retry counts; cost. KPI cards follow the picked Advanced Stats pattern + Mini Chart sparklines.
- Run detail: `summary.json` metrics, per-scenario table (thin rules, no zebra, hover-row lift), export JSON/CSV.

### 4.5 Prompt Lab (`/lab/prompt`)
- Edit system prompt / action schema / toggles (include RGB, wrist view, depth summary, seg ids, history length, structured output); pick scenario/seed/model; run a controlled episode; compare against the baseline trace for that seed.
- Prompt version field (`PROMPT_VERSION`) and diff; save variants locally (never commit secrets). Supports the PRIOR_ART ablation ask (RGB+sensor vs sensor-only as separate labeled tracks).

### 4.6 Scenario Studio (`/lab/scenario`, later)
- Top-down 60×60 table canvas; drag cubes, set color/height/name, place goal; live-generate the `Scenario` tuple / Python literal; validate bounds and 7 cm edge margin; "Run this scenario" (creates a temporary scenario via backend endpoint or copies code). This is a code-generator/visualizer, not a replacement for `scenarios.py` determinism.

### 4.7 Settings / Health (`/settings`)
- Backend status cards: PyBullet (importable, version), Coppelia (port 23000 reachable, app version, engine, render mode, headless capability from the last health probe); model catalog + default + paid badge; web token/host; artifact roots; cache size; theme/density/reduced-motion.
- Exact remediation commands when a dependency is missing (e.g., start `coppeliaSim.sh`, `pip install -r requirements-coppelia.txt`).

---

## 5. The 15 signature features (problem → description → data → phase)

| # | Feature | Problem solved | Description & data source | Phase |
|---|---|---|---|---|
| F1 | **Decision X-ray** | Opaque model decisions | Reconstruct per-turn exact prompt/images/JSON/raw response/parsed action/validator rule from `request_trace` + events; "what would pass" hint | W1/W2 |
| F2 | **Pixel inspector** | Seg/depth/perception hard to debug | Hover camera image → body id, metric depth, unprojected cm coordinate; click → highlight 3D object; uses `CameraInfo` matrices + seg | W2/W3 |
| F3 | **X-ray camera modes** | Understand sensor vs geometry | Toggle RGB / depth colormap / colorized seg / reconstructed point cloud (port `perception.py` unprojection to TS) | W1/W2 |
| F4 | **Ghost path + tolerances** | Why a move failed | Planned vs actual EE trail, 2 cm target sphere, 3/5 cm goal rings, accepted/rejected segment colors; from state/action | W3 |
| F5 | **Contact/force overlay** | Grasp failures | Contact points, weld state, finger force, velocity vectors; needs step telemetry + Coppelia contact API | W3 / P2 |
| F6 | **Agent narration** | Read traces faster | Rule-based plain-language play-by-play from events (no extra LLM); optional user-triggered LLM summary labeled as extra cost | W2 |
| F7 | **Paired Race view** | Compare models/backends | Synchronized dual replay + action diff + delta metrics | W4 |
| F8 | **Heatmap + failure taxonomy** | See the real bottleneck | Scenario×model success with Wilson CIs; timeout/DNS/IK/grasp/verify breakdown from termination categories | W2/W4 |
| F9 | **Episode filmstrip gallery** | Find interesting runs | Thumbnail cards + failure chips + success ring; from artifacts | W2 |
| F10 | **Cinematic auto-director + export** | Demo/share | Auto orbit, cut to wrist on grasp, slow on contact, settle on verify; export MP4/GIF or self-contained HTML replay | W4 |
| F11 | **Live digital twin** | Wow + real monitoring | ~30 Hz transform stream from step telemetry; active-joint glow, grasp pulse | W3 (needs hook) |
| F12 | **⌘K palette + keyboard deck** | Power-user speed | Jump to run/episode/turn/camera/backend; J/K step, Space play, 1–5 modes, F focus, R reset, ? shortcuts | W1/W2 |
| F13 | **Prompt Lab** | Controlled ablations | Edit prompt/toggles, rerun same seed, diff vs baseline; `PROMPT_VERSION` | W4 |
| F14 | **Scenario Studio** | Expand tasks visually | Drag-drop tabletop editor → `Scenario` tuple; later object/arm selection | W4+ |
| F15 | **Budget guard + cost ticker + mobile monitor** | Cost control / on-the-go | Pre-run estimate, hard cap, live token/cost; mobile read-only status + completion notification | W3/W4 |

Additional small delights (cheap): copy-as-JSON on every trace card; "open in Coppelia" deep link to the final `.ttt`; per-episode permalink; toast on episode end with success/failure; favicon that reflects live status; empty-state illustration of the arm with a one-click scripted demo (no API key needed — the offline baseline works without `OPENAI_API_KEY`).

---

## 6. Out-of-the-box / "wow" ideas (higher risk/reward)

- **Self-contained replay HTML:** bundle frames (as compressed images) + trace JSON into one shareable file with the same player — no server, safe to attach to issues/README.
- **README auto-assets:** a CLI/CI script renders the cinematic GIF + a success heatmap SVG from the latest artifacts and updates `docs/` (artifacts themselves stay git-ignored; commit only the small media).
- **3D point-cloud time scrub:** watch the reconstructed cloud converge as the arm moves; compare cloud vs ground-truth mesh to visualize perception error.
- **What-if slider for thresholds:** drag the 2 cm IK / 3 cm placement thresholds and watch historical episodes flip pass/fail (clearly labeled analysis, never changes recorded results).
- **Failure-mode clustering:** embed episode traces and cluster similar failures (timeout cluster vs reachability cluster) — later, optional.
- **Arm swap preview:** when Coppelia rig profiles exist, switch the 3D model between Panda and another arm with the same scene to preview reach envelopes (reachability heatmap over the table).
- **WebXR/AR tabletop (experimental, not committed):** view the table at true scale in AR on a capable device — explicitly a stretch goal, not MVP.
- **Ambient physical telemetry:** optional subtle sound (tick per turn, soft success/failure) with mute; off by default; never for the core workflow.

---

## 7. Frontend architecture refinements (event-sourced + step telemetry)

### 7.1 Event log as the single source
- The server appends every event to `events.jsonl` (existing) plus new `state` events; the WebSocket is a **tail** of that log; replay reads the same log. One reducer on the client turns events into `{turns, objects, robot, verification, timing}`.
- Add `schema_version`; readers use tolerant decoders and ignore unknown fields.
- Live sessions write to `artifacts/gui-sessions/<id>/` using the existing `EpisodeArtifacts` shape plus a GUI manifest; benchmark runs stay under `artifacts/live-evaluation/`.

### 7.2 State hook (backend)
- Add `SimState` + `read_state()` (see web spec §5) and an optional `step_observer` invoked inside `TableSim._step` / Coppelia `_advance` at a fixed cadence. The harness calls `on_state(...)` after observation and after each action; for smooth live motion it may also flush the bounded trajectory buffer.
- All sim reads happen on the worker thread; the asyncio layer only broadcasts immutable snapshots.

### 7.3 Rendering
- Three.js scene built from primitives + a loaded Panda GLB/URDF (asset route mounts `pybullet_data/franka_panda` read-only; primitive fallback). Coordinate conversion Z-up→Y-up via root rotation.
- Camera images are served as PNG endpoints rendered from npz (server-side, stdlib PNG encoder already exists in `intent._png_bytes`, or Pillow if added); depth/seg colorization can run server-side or in a Web Worker.
- Point cloud built from depth + `CameraInfo` matrices in a Worker; cap points; dispose on switch.

### 7.4 Contract testing
- Python fixture: run a scripted episode with a fake/mock model and dump the exact event/state JSON.
- A TS/JS test (node:test or Playwright) imports the same fixture and validates the reducer + protocol types; a Playwright smoke loads the app against a recorded artifact (no sim/model needed).
- After writing UI code, run the **21st `check` MCP tool** on changed files for motion/responsive/typography/a11y findings and fix applicable items.

---

## 8. References and what to take from each

### 8.1 21st app screens (taste recall — closest product patterns)
- **Manus — agent working + live computer viewer + playback:** https://21st.dev/ref/live-screen-manus/d25d2d7ec01694fe — take the split "reasoning stream | live surface + playback bar" hierarchy; RoboArm's analog is trace | 3D/cameras + timeline.
- **Rive — animation editor (canvas + hierarchy + inspector + state graph + timeline):** https://21st.dev/ref/live-screen-rive/00b7b1abc83e479c — take the three-zone editor geometry, right inspector tabs, bottom timeline, dark canvas with quiet chrome.
- **Arcade — interactive demo editor (step canvas + pan/zoom panel + easing/delay + timeline):** https://21st.dev/ref/live-screen-arcade/5b52adb41e104ee2 — take step-based timeline and per-step timing controls for replay.
- **Cursor Plugins (dense settings table):** https://21st.dev/ref/live-screen-cursor/875422cea93be54d — take the settings/health table density, tabs, search/filter, status dots.
- **Langdock Workflows (stat cards + filterable run table + row menu):** https://21st.dev/ref/live-screen-langdock/b383cb55224de0fa — take KPI cards + runs table + row actions for the benchmark page.
- **Chatbase Playground (config left + live preview right):** https://21st.dev/ref/live-screen-chatbase/03de7d601d73c945 — take Prompt Lab's config/preview split.

### 8.2 21st components (from `find`; gallery shown; user picked #19070)
- **Advanced Stats #19070 (PICKED):** https://21st.dev/@uilayout.contact/components/advanced-stats — KPI/stat layout.
- Command Palette **#23522** (motion): https://21st.dev/@ddoemonn/components/command-palette
- Stats Chart Tabs **#47779** (motion): https://21st.dev/@infiniterraetincelle/components/stats-chart-tabs
- Mini Chart **#9613**: https://21st.dev/@jatin-yadav05/components/mini-chart
- Stats Card **#7792** (motion): https://21st.dev/@kavikatiyar/components/stats-card
- Animated Stat Cards **#49738**: https://21st.dev/@themeocean/components/animated-stat-cards
- Volumetric Studio **#16314** (3D/volumetric inspiration only): https://21st.dev/@alexperezcedeno/components/volumetric-studio
- Focus Grid **#49888** (gallery/grid inspiration): https://21st.dev/@reacthive/components/focus-grid
- Note: these are structural/behavior references; **do not copy their branding/colors** — RoboArm uses the tokens in §2.1.

### 8.3 Inspo archive (real shipped sites studied)
- Orchestrator picked macrostructure **Feature Stack** (runners-up: Split Studio, Marquee Hero); category gravity: dark 58%, grotesk-sans 88%, warm accent pull 42%.
- **Sourcegraph** (`sourcegraph-com`): near-black `#0a0a0a`, red `#e8483a` accent, Poly Sans, sentence-case massive type, intensely technical clarity — take restraint and the red status family.
- **Qdrant** (`qdrant-tech`): deep indigo `#0a0a14→#193473` + magenta `#c60e40`, Mona Sans, blueprint grid overlay, cool/lunar precision — take the grid/blueprint motif and cool depth.
- **Puzzle.io** (`puzzle-io`): mint `#66f4b5` on deep purple `#341464`, General Sans — evidence a cool "success" mint works on dark.
- **Superlist** (`superlist-com`): cool blue `#048ce4`, Haffer — friendly-but-technical blue reference.
- **Dovetail changelog** (`dovetail-com--changelog`): `#0444fb` blue, Inter, dense data streams — changelog/activity-feed reference.
- Inspo guidance honored: first viewport complete above the fold; one vertical rhythm (clamp(72px,10vw,140px) for marketing sections — the app uses a tighter 8/12/16 px console rhythm instead); container padding-inline ≥24 px on marketing pages; include `<meta charset="utf-8">`.

### 8.4 Craft skills to load at implementation time
`frontend-design` (distinct visual identity), `emil-design-eng` (polish/motion details), `baseline-ui` (spacing/hierarchy cleanup), `fixing-accessibility`, `animate`/`choreograph` (motion sequencing), `web-design-guidelines`, `webapp-testing`/`browser-testing-with-devtools` (Playwright/DevTools verification), `21st check` MCP (automated UI rules).

---

## 9. Copy and voice

- Name things by what the user sees: "Workspace camera", "Wrist camera", "Placement check", "Decision trace", "Run". Avoid internal names in headings (`body_id` stays in mono data, not labels).
- Buttons name the outcome: "Run episode", "Stop run", "Copy trace", "Export replay", not "Submit"/"OK".
- Errors say what happened and the next action: "Coppelia isn't reachable on port 23000. Start it with `./coppeliaSim.sh`, then Retry." No vague toasts.
- Empty states direct action: no runs → "Run the offline scripted baseline (no API key needed)"; no API key → explain the key only needed for `--model`; Coppelia off → offer PyBullet.
- Keep the robotics/measurement vocabulary precise: distance in cm, depth in metres, latency in seconds, Wilson interval labeled, "verified" only when the oracle passes.

---

## 10. What to explicitly avoid

- Generic SaaS card soup with identical rounded cards + soft shadows everywhere.
- Acid-green-on-near-black or vermilion-on-black as the sole accent (the most common AI-dark-theme tell); our blue/violet + semantic status palette is specific to the data.
- ALL-CAPS decorative eyebrows and mono body text.
- Gradient washes as decoration; gradients only for data (charts, trails) and the one brand mark.
- Fake 3D chrome that doesn't map to sim state; every overlay must correspond to real data.
- Color-only pass/fail and red/green cube identity without labels.
- Auto-playing sound, looping decorative video, or motion that ignores reduced-motion.
- Building the React dashboard before the read-only replay/trace core proves the workflow.
