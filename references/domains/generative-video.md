# Domain Pack: Generative Video (Veo 3.1, I2V, R2V & First-Last Frame)

When to load: generating, rescuing, or hill-climbing AI-generated cinematic shorts, launch films, anime/stylized shorts, or mixed-media sequences using Google Vertex AI Veo 3.1 (`veo-3.1-generate-001`, `veo-3.1-fast-generate-001`, `veo-3.1-lite-generate-001`), Fal, or OpenRouter video models.

## 1. Mandatory Examples-First Pre-Flight (`EXAMPLES_LOG.md`)

Never write an API wrapper or spend a dollar on a video model from memory. Just as reading `fframes` examples unlocked real deterministic films, every generative-video run MUST log primary official docs and working code examples in `.dream-loop/EXAMPLES_LOG.md` **before** `verify_run.py pre-generate` will issue a spend ticket:

- **Vertex AI Veo 3.1 official notebooks** (`GoogleCloudPlatform/generative-ai/vision/getting-started/`):
  - `veo3_video_generation.ipynb` — GA model IDs (`veo-3.1-generate-001`, `veo-3.1-fast-generate-001`, `veo-3.1-lite-generate-001`), 4/6/8 s durations, 720p/1080p/4k, cinematography-first prompt formula.
  - `veo3_advanced_controls.ipynb` — **First + Last Frame interpolation** (`image` + `lastFrame`, 6 s or 8 s, 1080p) and **video extend** (+7 s).
  - `veo3_reference_to_video.ipynb` — **Reference-to-Video (`referenceImages`)** with up to 3 `asset` images (requires 8 s; mutually exclusive with `lastFrame`).
- **Live endpoint verification:** Confirm `HTTP 200` on the exact target GCP project/model IDs before generating. On credit-funded GCP projects (`kraj-gpu-credits`), use **1st-party Google SKUs only** (never 3rd-party Model Garden partner SKUs).

## 2. Mode Decision Rule & Prompt Architecture (No Rubbery Doll Glides)

Single-image I2V on a wide full-body 2D character produces stiff "paper-doll sliding on a treadmill" physics. Follow these hard rules:

1. **Choose the right mode per shot:**
   - **Character movement / blocking:** Default to **First + Last Frame (`--mode first-last`, 6 s)** so start and end poses force real physical weight transfer, OR **Reference-to-Video (`--mode r2v`, up to 3 asset refs, 8 s)** so Veo stages a fresh cinematic angle rather than warping one flat drawing.
   - **Plain single-image I2V (`--mode i2v`):** Allowed only for atmospheric *ma* holds, tight macro/hardware close-ups (wheels on asphalt, pouring tea, reflections), or subtle wind-in-hair 50 mm close-ups — NEVER an 8 s front-facing full-body doll glide.
2. **Cinematography-first prompt structure** (front-load camera & optics — Veo weights early tokens highest):
   `[Shot Type, Lens & Single Camera Move] + [Subject & Grounded Proportions] + [One Clear Physical Action] + [Lived-In Setting] + [35mm Film Lighting & Restraint] + [Diegetic Audio / SFX]`, paired with an explicit `negativePrompt` field (never write negatives only as prose).
3. **Never throw away wrappers in scratch dirs:** Run all Vertex AI Veo 3.1 calls through [`veo_runner.py`](../../scripts/veo_runner.py) with `--ticket .dream-loop/GENERATE_TICKET.json` so every clip is hash-logged and hard-capped by `BUDGET.json`.

## 3. Grounded Cinema Anti-AI-Slop Rules & Reference Calibration

AI image generators default to hyper-saturated "HDR Ghibli postcard" slop (neon sky, Disney/Epcot fantasy town, chibi 5.5-head mascot proportions, glowing gold magic trails, tack-sharp flat depth). Defeat this mechanically:

1. **Calibrate against the reference bar FIRST:** Extract native frames from the target reference film (e.g., Cofounder 3) and lock `TARGET.json`. Any mechanical check must pass on the reference itself before judging candidates.
2. **85/15 Real-World Grounding:** ~85% recognizable, slightly lived-in real-world textures (concrete sidewalks, timber/brick storefronts, utility poles, coffee cups, real shadows) + ~15% quiet speculative tech. Zero Epcot fantasy villages.
3. **Character Proportions & Shot Grammar:** Realistic young-adult anime proportions (~7 heads tall, restrained natural micro-acting, clean 2-tone cel shading over soft optical DoF backgrounds). Mix close-ups (`>= 20%` intimate face/hand/hardware shots), inserts, parallax windows, and two-shots; cut at motivated 2–4 s rhythm (long holds only as budgeted *ma*).
4. **Zero Non-Diegetic Sparkles:** Ban glowing gold footprints, neon sky webs, and magical light strings. Prove technology through physical objects (machined hardware, signage, crates, workshops, reflections).
5. **Run `cinema_slop_gate.py` BEFORE paid judging or Veo spend:**
   ```text
   python3 <skill>/scripts/cinema_slop_gate.py --target ref.png --candidate cand.png --out rounds/r01/cinema_slop.json
   ```
   Checks two-sided chroma/HDR overshoot (`AI_HDR_OVERSATURATION`), flat tack-sharp background (`FLAT_TACKSHARP_POSTCARD`), masked post-process delta & leakage (`VARIANT_TOO_WEAK_IN_MASK` / `VARIANT_MASK_LEAKAGE`), and temporal rigid-slide/frozen frames (`RIGID_SLIDE_OR_FROZEN_MOTION`).

## 4. Calibrated Hill Climb, Fable Advisor & Spend Order

1. **Spend order (hard gate):**
   - Lock `TARGET.json`, `EXAMPLES_LOG.md`, and calibrated `RUBRIC.md` (see [generative-video-rubric.md](../../templates/generative-video-rubric.md)).
   - Hill-climb **stills first** until they pass `prefilter_gate.py` + `cinema_slop_gate.py` and score `>= 8/10` in 2-order swapped blind A/B (`ab_judge.py` + `tie/tie` null pair) against the reference anchor.
   - Run `verify_run.py pre-generate` to issue `GENERATE_TICKET.json` under `budget_cap_usd`.
   - Test motion on the **cheapest coupon first** (`veo-3.1-lite-generate-001` or `veo-3.1-fast-generate-001`, 4–6 s, 720p) before promoting winning shot grammar to `veo-3.1-generate-001` 1080p.
   - Change **one causal variable per round** (staging/acting before filters); escalate mechanism after 2 non-wins ([Dream-RSI](../dream-step.md)).
2. **Fable Advisor decision boundaries (automatic, free harness path):**
   If you have an external advisor/critic CLI (set `ADVISOR_LANE` to its path, plus `ADVISOR_SLOT_ROOT` if it needs one; used by `ab_judge.py --runner advisor-lane`), consult it using plain-English boundaries (*"consult the advisor before locking the rubric/look and again before finalizing"*, NEVER `call advisor()` or Fable-as-main) at: (a) Preflight/Rubric lock, (b) Round-0 look vs reference critique, and (c) 2-strike Dream-RSI escalation. Verify `path=FREE` via `advisor-classify.py`.
3. **Audio & Voice Provenance:** Follow [`audio-targets.json`](../audio-targets.json) (`-14.0 ± 1.0 LUFS`, `<= -1.5 dBTP` on final AAC mux). Require `AUDIO.md` with real provenance (VSCO-2 CE, licensed shortlist, or auditioned native Veo foley + settled voices — never unnamed synth placeholders or denied TTS voices).
4. **Done Gate:** A run is done ONLY when `verify_run.py done --run-dir .dream-loop --deliverable <final.mp4>` exits `0` and full end-to-end watch notes exist. Any non-zero exit means status is `BLOCKED`, never `done`.
