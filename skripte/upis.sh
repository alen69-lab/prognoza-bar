#!/usr/bin/env bash
# Upis promjena u repozitorijum: bash skripte/upis.sh "Poruka" putanja1 putanja2 ...
# Više poslova upisuje u isto vrijeme, pa se fajlovi ne spajaju (git merge/rebase), nego se cijeli fajlovi iz ovog posla
# prenesu na najnovije stanje grane. Izuzetak su arhivirani proračuni (arhiva/runovi, arhiva/ansambl): jednom sačuvan
# proračun se ne mijenja, pa ostaje onaj koji je prvi upisan. Prethodne verzije ostaju u istoriji.
# Poslovi samo dodaju i mijenjaju fajlove; brisanje se ovdje ne prenosi.
set -u
export GIT_OPTIONAL_LOCKS=0
msg="$1"; shift
git config user.name "prognoza-bar"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git config gc.auto 0
git config maintenance.auto false
grana=$(git symbolic-ref --short HEAD)
for p in "$@"; do [ -e "$p" ] && git add "$p"; done
if git diff --cached --quiet; then echo "nema promjena"; exit 0; fi
poruka="$msg $(date '+%d.%m.%Y. %H:%M')"
git commit -q -m "$poruka" || exit 1
moj=$(git rev-parse HEAD)
osnova=$(git rev-parse HEAD~1)
mapfile -d '' -t moji < <(git diff --name-only --no-renames -z --diff-filter=d "$osnova" "$moj")
lista=$(mktemp)

prenesi() {
  git fetch -q origin "$grana" || return 1
  local vrh f n=0
  vrh=$(git rev-parse FETCH_HEAD)
  if [ "$vrh" = "$osnova" ]; then
    git reset -q --hard "$moj"   # niko nije upisao u međuvremenu
    return
  fi
  git reset -q --hard "$vrh" || return 1
  : > "$lista"
  for f in "${moji[@]}"; do
    case "$f" in
      arhiva/runovi/*|arhiva/ansambl/*)
        if [ -e "$f" ]; then echo "već arhivirano: $f"; continue; fi ;;
    esac
    printf '%s\0' "$f" >> "$lista"
    n=$((n + 1))
  done
  if [ "$n" -gt 0 ]; then
    git checkout -q "$moj" --pathspec-from-file="$lista" --pathspec-file-nul || return 1
  fi
  git diff --cached --quiet || git commit -q -m "$poruka"
}

for i in 1 2 3 4 5 6; do
  if prenesi && git push -q origin "HEAD:$grana"; then
    echo "upisano: $(git rev-parse --short HEAD)"
    exit 0
  fi
  echo "pokušaj $i nije uspio"
  sleep $((i * 5 + RANDOM % 5))
done
exit 1
