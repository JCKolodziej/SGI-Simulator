#!/bin/bash
# reports.sh SGI_PLAY_DIR OUT_DIR : all sgisim reports and comparisons of the plan (run from anywhere; sgisim must be installed)
cd "$1" || exit 1
O="$2"; rm -rf "$O"; mkdir -p "$O"
for s in oversight-light oversight-heavy conflict-default; do
  sgisim report games/$s --out "$O/report-$s"
  sgisim compare games/$s --a claude-opus --b claude-haiku --out "$O/$s-opus-vs-haiku"
  sgisim compare games/$s --a claude-opus --b claude-sonnet --out "$O/$s-opus-vs-sonnet"
  sgisim compare games/$s --a claude-sonnet --b claude-haiku --out "$O/$s-sonnet-vs-haiku"
done
sgisim compare games --a light --b heavy --out "$O/light-vs-heavy-all"
for m in opus sonnet haiku; do sgisim compare games --a light+claude-$m --b heavy+claude-$m --out "$O/light-vs-heavy-$m"; done
