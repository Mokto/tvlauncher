#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
log=$(mktemp)
trap 'rm -f "$log"' EXIT
export FILM_STATE='{"subMode":"on","subLang":"dan","direct":"force"}'
if ! sh tools/film-sim.sh \
   '2:down,3:enter,4:up,5:up,6:enter,7:down,8:enter,14:down,15:enter,16:up,17:up,18:enter,19:down,20:enter,25:esc,26:esc,27:esc' \
   '10:down,11:enter,12:up,13:enter,16:esc,17:esc' \
   '2:down,3:enter,4:down,5:down,6:enter,10:esc,11:esc' \
   '10:esc,11:esc' >"$log" 2>&1 ||
   [ "$(awk '/film: starts with audio/ {sub(/.* and subtitle /, ""); print}' "$log")" != \
      "$(printf '%s\n' 'Some(3), second None' 'Some(3), second Some(5)' 'None, second None' 'Some(4), second None')" ] ||
   ! grep -q 'second subtitle Some(SubSel { index: 4, server: false })' "$log" ||
   ! grep -q 'second subtitle Some(SubSel { index: 5, server: true })' "$log" ||
   ! grep -Eq 'subtitle on at 9[0-9]{3} ms' "$log" ||
   ! grep -Eq 'subtitle on at 10[0-9]{3} ms' "$log" ||
   ! grep -Eq 'subtitle on at 20[0-9]{3} ms' "$log" ||
   ! grep -q 'REPORT /Sessions/Playing/Stopped' "$log"; then
    tail -80 "$log"
    exit 1
fi
printf '%s\n' 'Dual subtitles and per-title selection restore passed'
