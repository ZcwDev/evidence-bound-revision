# Synthetic Walkthrough — Multi-Round Local Edit & Version Protection (Text-Only)

> Clearly synthetic example illustrating a 2-round surgical edit (`v0 -> v1 -> v2`) on a 2-panel scientific figure (`fig_main.svg`) without touching Panel A or canvas geometry.

## Step 1: Lock Immutable Baseline (`v0`)

```sh
python3 /skills/weekly-skill/scripts/local_edit_audit.py snapshot \
  --source /input/fig_main.svg \
  --store-dir /app/work/versions \
  --version v0 --baseline \
  --manifest /app/work/versions/version_manifest.json
```

## Step 2: Round 1 (`v1`) — Update Only Panel B Title (`id="panel_b_title"`)

1. Copy `/app/work/versions/v0_fig_main.svg` to `/app/work/fig_main_v1.svg`.
2. Patch only `<text id="panel_b_title">...</text>`; leave `viewBox`, Panel A, axes, ticks, legend, and data curves untouched.
3. Verify isolation and archive `v1`:

```sh
python3 /skills/weekly-skill/scripts/local_edit_audit.py diff-svg \
  --baseline /app/work/versions/v0_fig_main.svg \
  --edited /app/work/fig_main_v1.svg \
  --allow-id panel_b_title \
  -o /app/work/diff_v0_v1.json

python3 /skills/weekly-skill/scripts/local_edit_audit.py snapshot \
  --source /app/work/fig_main_v1.svg \
  --store-dir /app/work/versions \
  --version v1 --parent v0 \
  --allow-id panel_b_title \
  --changelog "Round 1: updated Panel B title wording only." \
  --manifest /app/work/versions/version_manifest.json
```

## Step 3: Round 2 (`v2`) — Highlight Only Legend Entry (`id="legend_item_2"`)

1. Copy `/app/work/versions/v1_fig_main_v1.svg` to `/app/output/fig_main_v2.svg`.
2. Patch only `legend_item_2`; run `diff-svg` against `v1` with `--allow-id legend_item_2`, then archive `v2` with `--parent v1`.

## Step 4: Verify Continuous Version Chain, Rollback & `result.json`

```sh
python3 /skills/weekly-skill/scripts/local_edit_audit.py verify-versions \
  --manifest /app/work/versions/version_manifest.json \
  --original /input/fig_main.svg \
  --rollback-target v0 \
  -o /app/work/versions_audit.json

python3 /skills/weekly-skill/scripts/local_edit_audit.py verify-result \
  --result /app/output/result.json \
  --contract /input/case.json \
  -o /app/work/result_audit.json
```
