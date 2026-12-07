---
name: audio-dsp-electric-jungle-ambisonics
id: audio.dsp.electric_jungle_ambisonics
version: 1.0.0
level: 1
domain: audio
runtime: python3.12
---

# Electric Jungle Ambisonics & 4-Wheel EV MetaSounds DSP

Synthesizes a deterministic, cinema-grade **48 kHz 16-bit Stereo WAV** (`electric_dreams_audio.wav`) and `audio_manifest.json` in pure Python 3.12 stdlib, matching Epic *Electric Dreams* MetaSounds procedural audio. Consumes either parametric profiles (`params.json`) or live 60 Hz vehicle telemetry (`telemetry.json` from `godot.vehicle.jolt_offroad`).

## DSP Architecture (5 Signal Stages)
1. **4-Wheel Independent Electric Motor Synth:** Each wheel (FL/FR/RL/RR) runs a phase-continuous oscillator with fundamental inverter carrier strictly proportional to wheel RPM (`f0(t) = rpm(t) * 0.25`), 2nd and 3rd stator harmonics, and torque-modulated high-frequency PWM switching sideband shimmer, subtly detuned and stereo-panned across wheel arches.
2. **Tire-Gravel & Modal Rock-Clatter Foley:** Seeded granular bandpass noise modulated by tire `slip` and speed, plus 3-mode exponentially damped resonant thuds (`180 Hz + 520 Hz + 1150 Hz`) and impact transients triggered at each `rock_impacts` timestamp.
3. **Interactive Creek Water Splash & Canyon Stream:** Dual-band 2-pole state-variable fluid turbulence resonators (`400–2200 Hz` frothy wheel-well spray + `120–350 Hz` deep hydrodynamic bow-wave rush) strongly modulated (`>= +6 dB` in `350–2400 Hz`) during creek submersion (`submersion > 0.2`).
4. **1st-Order Ambisonics (ACN/SN3D B-Format W, X, Y, Z → Binaural Stereo Decode):** Encodes spatialized jungle canopy wind, tropical cicada chorus (`+55°`), canyon stream & opposite-wall reflections (`-40°` / `+48°`), and echoing off-axis jungle bird chirps (`-65°` / `+70°`) into `(W, X, Y, Z)` and decodes to binaural stereo `(L, R)` using frequency-dependent head-shadow ILD and fractional-sample interpolated ITD crossfeed.
5. **Studio Master Bus:** 1-pole DC blocker, click-free edge ramps, smooth `tanh` soft-limiter targeting `-2.5 dBFS` peak (strictly `<= -1.2 dBFS`, zero clipped samples), and deterministic integer PCM16 WAV encoding.

## Call Example
```bash
python3.12 impl/motor_ambisonics.py <in_dir> <out_dir>
```
- `<in_dir>/params.json`: `seed`, `duration_s` (default `4.0`, supports `24.0` full film), `sample_rate` (`48000`), `rpm_curve`, `creek_window`, `slip_level`, `ambisonic_jungle_gain`, `rock_impacts`.
- `<in_dir>/telemetry.json` (optional): 60 Hz vehicle frames containing `wheels[4].rpm`, `slip`, `submersion`, `speed_ms`, and `rock_impacts`.

## Failure Modes Caught by Verifier
- Static looped motor hum decoupled from vehicle RPM trajectory (fails spectral peak Pearson `r >= 0.94` and mean relative error `<= 0.04`).
- Mono-collapsed stereo bus (`L == R`, fails binaural difference `RMS(L - R) >= 0.008`).
- Missing or flat creek submersion turbulence modulation (fails `400–2400 Hz` non-motor energy boost `>= +4.0 dB`).
- Hard clipping (`peak_dbfs > -1.0` or `|s| >= 32760`), DC offset (`|mean| >= 0.002`), or silent output (`rms_dbfs < -38.0`).
