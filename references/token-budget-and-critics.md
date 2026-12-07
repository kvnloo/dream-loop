# Deterministic Critics, Decomposed Rubrics & Token-Budget Allocation

> Field doctrine distilled from replaying **143 historical visual successes** (Quackles 200MP & 5 Blender scenes, Desert Temple Guard, Hamada Lab, GEV Wintercats Look-C, North Star Railworks, localSBOs twins) and **312 historical dream-loop failures** (`ledgers/dream-loop-failures.jsonl`).

## 1. Why Hill-Climbs Burn Tokens & Plateau

1. **Paying VLM critic tokens on mechanically broken frames:** Running a vision-language model on a 0.7%-delta tint sweep (`F5b`), a clipped-white sky blowout, a 3%-of-frame distant silhouette, or flat solid-color primitives (`F5d` / `S3`) wastes 100% of those critic tokens while producing noisy prose rationalizations.
2. **Coarse 0–10 monolithic rubrics (`±0.7–0.9` rating noise):** Asking a single LLM session *"rate this 0–10 against the target"* conflates silhouette, material micro-breakup, exposure, and lighting into one noisy scalar. Models systematically over-reward smooth/clean CG renders over messy real-world weathering and miss canonical geometric parts.
3. **Polishing the wrong generator class (`F5f`):** Running rounds 3–10 of shader/bloom tweaks on primitive Three.js cylinders when the gap is `FORM` or `ASSET` (a real beveled Blender/CAD/Hunyuan3D mesh + PBR textures) burns 10× the tokens of switching mechanisms immediately after Strike 2.
4. **Full-resolution / full-scene rendering during coarse blockout:** Spending 256-spp 4K renders or giant tiled-critic batches before silhouette IoU, camera framing, and broad light direction lock wastes both GPU wall-clock and vision tokens.

---

## 2. The 5-Tier Deterministic Critic Funnel (Spend Tokens Only Where They Matter)

| Tier | Cost | Mechanism | What It Eliminates / Decides |
|---|---:|---|---|
| **Tier 0 — Mechanical Pre-Filter (`scripts/prefilter_gate.py`)** | **0 tokens** (~150 ms) | NumPy / Pillow / `blowout_gate.py` / `crop_gate.py` / `structure_gate.py` | **Kills 60–80% of bad candidates for free:** rejects `< 3/255` parent sameness (`F5b`), flags untextured primitive slop via mid-band texture & edge ratios (`S3`), fails `RGB >= 250` blowout `> 0.05%`, checks coarse structure correlation, and triggers **2-strike mechanism escalation** from `rounds.jsonl`. |
| **Tier 1 — Fast Low-Res Clay & Silhouette Lock** | **~10% of budget** | 512px clay / 16–32 spp Cycles or wireframe overlay + `overlay.py` | Locks camera focal length, subject scale (`>= 40%` frame height), ground contact, and major canonical silhouette parts BEFORE touching shaders or high-res textures. |
| **Tier 2 — Decomposed Binary/Anchored Aspect Rubric** | **~15% of budget** | Focused checklist scored strictly as `PASS / PARTIAL / FAIL` per independent axis (`SILHOUETTE_PARTS`, `SCALE_CONTACT`, `VALUE_KEY_LIGHT`, `MATERIAL_MICROBREAKUP`, `ATMOSPHERE_DEPTH`, `CANON_DETAILS`) | Replaces fuzzy 0–10 prose with **falsifiable, element-specific assertions** (e.g., *"Are the 3 radial bronze cooling scoops distinct from the aluminum turbine shell?"*, *"Is visible metal edge-wear/grime present at panel seams?"*). |
| **Tier 3 — Targeted Semantic-Crop Critics** | **~55% of budget (The Hardest Part!)** | Native 1:1 crops ONLY on failing regions (`tile_splitter.py --semantic`) + one causal fix per round | Concentrates frontier reasoning and high-res lookdev tokens strictly on the hardest 20% of pixels: hero masks/faces, mechanical intakes, chrome reflections, contact shadows, and seam weathering. |
| **Tier 4 — Swapped Blind A/B + Null Control (`ab_judge.py`)** | **~20% of budget** | 2-order swapped blind sessions + byte-identical `parent vs parent` null pair (`tie/tie`) | Runs **only** on candidates that passed Tiers 0–3, proving genuine perceptual win above judge noise. |

---

## 3. Deterministic Mechanism-Escalation Ladder

Never allow more than **two consecutive non-winning rounds** in the same mechanism class (`prefilter_gate.py --rounds-jsonl`). On Strike 2, mechanically escalate one rung up:

```text
1. GRADE (exposure / color / bloom / fog)
     ↓  (2 non-wins → stop grading!)
2. MATERIAL_PBR (PolyHaven/baked albedo + roughness + normal + cavity edge-wear + HDRI)
     ↓  (2 non-wins → shader cannot fix silhouette!)
3. FORM_SUBD (Blender bpy beveled multi-part mechanical assembly / Sub-D / displacement)
     ↓  (2 non-wins → procedural bpy hit organic/complex ceiling!)
4. REAL_ASSET_CAD_OR_HUNYUAN (official/CC0 3D CAD download, Hunyuan3D-2mv / TRELLIS.2 multi-view GLB)
     ↓  (2 non-wins → real-time shader/bake gap!)
5. BLENDER_CYCLES_OR_PLATE (Metal GPU Cycles path-traced lookdev -> baked GLB or Plate-First 2.39:1 hero)
```

---

## 4. Command Integration

Run `prefilter_gate.py` as the mandatory mechanical gate immediately after every render and **before** `ab_judge.py`:

```bash
python <skill>/scripts/prefilter_gate.py \
  target.png candidate.png \
  --parent parent.png \
  --rounds-jsonl .dream-loop/rounds.jsonl \
  --gap-class FORM \
  --out rounds/r01/prefilter.json
```

If exit code is `2`, **do not invoke paid VLM judges** — read `recommended_actions` and execute the structural or mechanism escalation immediately.
