# Calibrated Generative-Video Hill-Climb Rubric Template

Re-score the **Reference Anchor** in every blind round alongside parent and candidate (2-order swapped blind A/B + byte-identical parent-vs-parent null pair expecting `tie/tie`). Never trust uncalibrated absolute numbers across sessions.

## Calibration Rule
- **Reference Anchor (e.g., Cofounder 3):** Must score **`>= 9/10`** on this rubric. If the reference fails any criterion, fix the criterion before scoring candidates.
- **Low Anchor (e.g., uncalibrated AI-filter postcard):** Should score **`<= 3/10`**.
- **Veo Spend Gate:** Still keyframes must pass all mechanical gates (`blowout_gate.py`, `prefilter_gate.py`, `cinema_slop_gate.py`) AND score **`>= 8/10`** against the reference anchor before calling `verify_run.py pre-generate`.

## 10-Point Scored Rubric (1 = Pass, 0 = Fail)

| # | Axis | Pass Criterion (Grounded Cinema Bar) | Mechanical / Critic Check |
|---|---|---|---|
| 1 | **85/15 World Grounding** | >=85% recognizable lived-in real-city surfaces/architecture; <=15% quiet speculative tech; zero Epcot/fantasy-village tropes | Blind critic vs ref |
| 2 | **Character Proportions** | Realistic young-adult proportions (~7 heads), natural facial features, zero wide-eyed chibi/mascot look | Blind critic (`>=40%` crop) |
| 3 | **Cel vs Background Separation** | Crisp 2-tone cel character shading cleanly separated from softer painted background with real optical DoF/bokeh | `cinema_slop_gate.py` + critic |
| 4 | **Film-Stock Chroma Restraint** | Saturation, single-channel clipping, and aerial haze stay inside the reference target's calibrated band | `cinema_slop_gate.py` (`AI_HDR_OVERSATURATION`) |
| 5 | **Zero Non-Diegetic Sparkle** | No glowing gold footprints, neon sky lattices, floating magic threads, or HUD spam; all light has a physical source | Blind critic |
| 6 | **Shot Grammar & Variety** | Deliberate mix of wide, 3/4 tracking, insert, and `>=20%` intimate close-ups; distinct panel compositions | Cross-panel corr + critic |
| 7 | **Natural Acting & Weight** | Specific micro-acting (half-smile, blink, gaze shift, real push-off weight) — zero stiff T-pose or frozen open-mouth smile | `cinema_slop_gate.py` motion + critic |
| 8 | **Physical Tech Proof** | Autonomy/capability proven via physical objects (machined hardware, workshops, signage, interactions), not overlays | Blind critic |
| 9 | **Cross-Cut Identity Lock** | Face, wardrobe, proportions, and signature hardware stay consistent across cuts and angles | `compare_sheet.py` + critic |
| 10 | **Pacing, Sound & Watch Gate** | Motivated 2–4 s cuts + budgeted *ma*, real audio provenance (`AUDIO.md`, `-14 LUFS`, `<= -1.5 dBTP`), zero freezes/flashes | `verify_run.py done` + full watch |

## Promotion & Dream-RSI Escalation
- **Accept candidate** only when: (1) all Tier-0 mechanical gates exit `0`, (2) swapped blind A/B agrees on BOTH orders (no split collapsed into an average!), (3) parent-vs-parent null pair returns `tie/tie`, and (4) Bradley-Terry / rubric margin `>= +0.5`.
- **2-Strike Dream-RSI:** Two consecutive non-wins in the same gap class MUST escalate mechanism class (e.g. `PROMPT -> KEYFRAME_REFRAME -> FIRST_LAST_INTERPOLATION -> R2V_MULTI_ASSET -> MODEL_SWAP_OR_HYBRID_FFRAMES`) instead of nudging prompt adjectives.
