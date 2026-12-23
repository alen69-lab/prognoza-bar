#!/usr/bin/env bash
# Upis promjena u repozitorijum: bash skripte/upis.sh "Poruka" putanja1 putanja2 ...
# Ako je neko u međuvremenu upisao isti fajl, uzima se cijeli fajl iz ovog posla (noviji je) i ispisuje se koji je to
# fajl. Prethodna verzija ostaje u istoriji. Bez toga bi sukob u jednom fajlu odbacio sve što je posao preuzeo.
set -u
msg="$1"; shift
git config user.name "prognoza-bar"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for p in "$@"; do [ -e "$p" ] && git add "$p"; done
if git diff --cached --quiet; then echo "nema promjena"; exit 0; fi
git commit -q -m "$msg $(date '+%d.%m.%Y. %H:%M')"

u_toku() { [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]; }

uskladi() {
  git pull -q --rebase && return 0
  u_toku || return 1   # nije sukob nego mreža ili slično
  local f
  while IFS= read -r -d '' f; do
    echo "sukob: $f, uzima se verzija ovog posla"
    # u rebase-u je "theirs" commit koji se prenosi, dakle ovaj posao; ako ga je posao obrisao, briše se
    if git checkout -q --theirs -- "$f" 2>/dev/null; then git add -- "$f"; else git rm -q --cached -- "$f"; rm -f -- "$f"; fi
  done < <(git diff --name-only --diff-filter=U -z)
  if git diff --cached --quiet; then git rebase --skip; else GIT_EDITOR=true git rebase --continue; fi
  if u_toku; then git rebase --abort; return 1; fi
}

for i in 1 2 3 4 5; do
  uskladi && git push -q && exit 0
  sleep $((i * 7))
done
exit 1
