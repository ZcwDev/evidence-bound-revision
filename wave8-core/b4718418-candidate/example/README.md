# Public example (synthetic) — Harbor-layout rehearsal

`case-01/` is a **100% synthetic** example, not a formal hidden case: four 16-bit frames (two groups × two channels)
with injected nuclei / tubulin blobs, `um_per_px = 0.325`, a 20 µm parent scale bar and a 2× inset with its own 5 µm bar.
Every number is declared in `case-01/case.json`; the frames live in `case-01/frames/`.

```sh
sh example/run_example.sh
```

What it proves: the generator reads `/input/case.json` style layouts, composes panels with exact `bar_px = bar_um / um_per_px`,
wraps long LUT footers inside the canvas, writes byte-exact panel pixels into `figure.png` (overlay composited, no resampling),
exports editable `figure.svg` and vector `figure.pdf`, fills every `output_contract.required_fields` in `result.json`
(also when refusing with `insufficient_evidence` / `failed`), and passes the three audit gates in `--strict` mode.

Refusal path: remove `um_per_px` or the inset bar length from `case.json` → exit 2, `status: insufficient_evidence`,
no figure files, `result.json` still complete.
