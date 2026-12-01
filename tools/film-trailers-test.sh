#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
log=$(mktemp)
trap 'rm -f "$log"' EXIT
export FAKE_TRAILERS=1 FAKE_RECAP=1 RESUME_TICKS=120000000 FILM_STATE='{"direct":"force"}'
for clip in trailer:m1=trailer1 trailer:season2=trailer2 recap:1:season2=recap; do
    if ! FILM_SPEC="${clip%=*}" sh tools/film-sim.sh '3:esc,4:esc' >"$log" 2>&1 ||
       ! grep -Eq "film: Test ${clip#*=} .* resume at 0 s" "$log" ||
       ! grep -q 'film: Play 1' "$log" || ! grep -q '^RANGE ' "$log" || grep -q '^REPORT ' "$log" ||
       grep -q 'film: up next' "$log"; then
        tail -80 "$log"
        exit 1
    fi
done
printf '%s\n' 'Movie and season trailers and the curated recap played from the start without progress reports'
