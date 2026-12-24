#!/bin/bash
# reports.sh SGI_PLAY_DIR OUT_DIR PART [LAST_SEED] : the reports and comparisons of the plan (sgisim must be installed).
# Works on a copy of the finished games, so games still being played never count.
P="$(cd "$1" && pwd)"; mkdir -p "$2"; O="$(cd "$2" && pwd)"; PART=$3; LAST=${4:-10}
G=$(mktemp -d)/games; W="A B C"; [ "$PART" = 2 ] && W="D E"
for w in $W; do for m in opus sonnet haiku; do for s in $(seq 1 $LAST); do
  f=$(ls "$P/games/$w/claude-$m-s$s/chat/"*.jsonl 2>/dev/null)
  if [ -n "$f" ] && grep -q '"type": *"summary"' "$f"; then mkdir -p "$G/$w"; cp "$f" "$G/$w/"; else echo "MISSING $w $m $s"; fi
done; done; done
cd "$G/.." || exit 1
q() { sgisim "$@" > /dev/null || echo "FAILED: $*"; }
for w in $W; do q report games/$w --out "$O/report-$w"; done
pair() { # worlds X and Y: all models, then each one
  q compare games/$1 games/$2 --out "$O/$1-vs-$2-all"
  for m in opus sonnet haiku; do q compare games/$1 games/$2 --a claude-$m --b claude-$m --out "$O/$1-vs-$2-$m"; done; }
models() { q compare games/$1 --a claude-opus --b claude-haiku --out "$O/$1-opus-vs-haiku"
  q compare games/$1 --a claude-opus --b claude-sonnet --out "$O/$1-opus-vs-sonnet"
  q compare games/$1 --a claude-sonnet --b claude-haiku --out "$O/$1-sonnet-vs-haiku"; }
if [ "$PART" = 2 ]; then pair D E; models E; else pair A B; pair A C; models B; fi
SC="$P/../sgi-simulator/scenarios"
for w in $W; do for m in opus sonnet haiku; do q compare games/$w --a claude-$m --baseline fake --scenarios "$SC" --out "$O/$w-$m-vs-script"; done; done
ls "$O"
