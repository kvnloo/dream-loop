# Multi-Theme Branching & Concept-First Gate

## 1. Concept-First Gate (Why `Target: none` Fails)

Never write product HTML, UI, or Three.js scene code before locking at least 3 distinct visual concept targets (`A`, `B`, `C`) via image generation or camera-edited captures of an existing 3D viewport.

- Measuring inter-variant RGB delta (`>= 3/255`) proves only that variants differ from each other, **not** visual craft, aesthetic cohesion, or reference fidelity. Coding variants blind without locked visual targets produces ungrounded output.
- **Required order for Round 0:**
  1. Resolve canonical owner taste preferences and any owner-approved references.
  2. Generate `>= 3` genuinely distinct concept target images (`A`, `B`, `C`) spanning distinct aesthetic mechanisms (silhouette, palette, lighting, composition, material warmth), each recorded in `TARGET.json` with its SHA-256 hash and self-review notes.
  3. Only build or refine implementation against an explicit concept target (either the owner's single chosen direction or isolated parallel per-theme tracks).

## 2. Multi-Theme Directory Layout & Parallel Mode

Owners frequently choose either to commit to ONE direction early (`pick_one`) or to keep iterating multiple distinct aesthetic themes in parallel (`iterate_parallel`). Isolate each theme's lineage cleanly inside the product workspace's gitignored `.dream-loop/` directory:

```text
.dream-loop/
  CURRENT.json                # active selection, parallel_themes list, and owner decision state
  pick-sheet-round0.png       # full-frame labelled A/B/C comparison sheet
  themes/
    theme-a/
      TARGET.json             # concept image path, sha256, mechanism thesis, and anchor crops
      target.png
      rounds/r01/             # capture, control, crop/structure/blowout gates, fresh critic verdict
      CURRENT                 # pinned passing round for theme-a
    theme-b/
      ...
    theme-c/
      ...
```

Rules for `iterate_parallel`:
- Never mix assets, design tokens, shaders, or post-process overrides across `theme-a`, `theme-b`, and `theme-c`.
- Every theme branch runs its own no-change control (`< 1/255`), candidate-vs-parent delta (`>= 3/255`), optical blowout check, fresh read-only critic, and desktop/mobile viewport checks.
- For interactive web applications, expose a clean query switcher such as `?theme=a|b|c` sharing underlying application state while cleanly swapping typography, palette, lighting, and material tokens.
