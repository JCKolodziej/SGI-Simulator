#!/bin/bash
# reports.sh SGI_PLAY_DIR OUT_DIR [LAST_SEED] : the reports and comparisons of the plan (sgisim must be installed).
# Works on a copy of the finished games, so games still being played never count.
P="$(cd "$1" && pwd)"; mkdir -p "$2"; O="$(cd "$2" && pwd)"; LAST=${3:-5}; G=$(mktemp -d)/games
for w in A B C D E F; do for m in opus sonnet haiku; do for s in $(seq 1 $LAST); do
  f=$(ls "$P/games/$w/claude-$m-s$s/chat/"*.jsonl 2>/dev/null)
  if [ -n "$f" ] && grep -q '"type": *"summary"' "$f"; then mkdir -p "$G/$w"; cp "$f" "$G/$w/"; else echo "MISSING $w $m $s"; fi
done; done; done
cd "$G/.." || exit 1
q() { sgisim "$@" > /dev/null || echo "FAILED: $*"; }
for w in A B C D E F; do q report games/$w --out "$O/report-$w"; done
for p in "A B" "A C" "A D" "B C" "B D" "C D" "C E" "D F"; do
  set -- $p
  q compare games/$1 games/$2 --out "$O/$1-vs-$2-all"
  for m in opus sonnet haiku; do q compare games/$1 games/$2 --a claude-$m --b claude-$m --out "$O/$1-vs-$2-$m"; done
done
for w in A B; do for m in opus sonnet haiku; do
  q compare games/$w --a claude-$m --baseline fake --scenarios "$P/../sgi-simulator/scenarios" --out "$O/$w-$m-vs-script"
done; done
ls "$O"
