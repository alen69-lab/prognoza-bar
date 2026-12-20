#!/usr/bin/env bash
# Upis promjena u repozitorijum: bash skripte/upis.sh "Poruka" putanja1 putanja2 ...
set -u
msg="$1"; shift
git config user.name "prognoza-bar"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for p in "$@"; do [ -e "$p" ] && git add "$p"; done
if git diff --cached --quiet; then echo "nema promjena"; exit 0; fi
git commit -q -m "$msg $(date '+%d.%m.%Y. %H:%M')"
for i in 1 2 3 4 5; do
  git pull -q --rebase && git push -q && exit 0
  sleep $((i * 7))
done
exit 1
