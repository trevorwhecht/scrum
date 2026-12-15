#!/usr/bin/env bash
# Bring a cloud job's folder home: artifacts-home.sh <repo> <scrum dir> <id>
# Fetches origin's scrum-artifacts/<id> into the job's own ref refs/scrum-home/<id> (never FETCH_HEAD: several
# cloud-home sessions share one checkout), copies scrum/jobs/<id> into <scrum dir>/jobs/<id> except feature.md
# only when the commit subject is exactly "[scrum <id>] artifacts", then deletes the branch (never forced).
# Prints one last line: "artifacts: home", "artifacts: no branch", "artifacts: kept ..." or "artifacts: FAILED <error>".
# A missing branch (ls-remote --exit-code returns 2) exits 0; any other failure is tried 3 times, then exits 1.
# SCRUM_ARTIFACTS_PAUSE is the pause in seconds between tries (default 5).
REPO=$1; F=$2; ID=$3
if [ -z "$REPO" ] || [ -z "$F" ] || [ -z "$ID" ]; then
  echo "artifacts: FAILED usage: artifacts-home.sh <repo> <scrum dir> <id>"; exit 1
fi
H="refs/scrum-home/$ID"; B="scrum-artifacts/$ID"; G=(git -C "$REPO")
T=$(mktemp -d)
trap 'rm -rf "$T"; "${G[@]}" update-ref -d "$H" >/dev/null 2>&1' EXIT

# One try. Prints the outcome line on success (return 0, or 2 for a missing branch); on failure prints git's error
# (return 1).
try() {
  local out rc
  out=$("${G[@]}" ls-remote --exit-code origin "refs/heads/$B" 2>&1); rc=$?
  [ "$rc" = 2 ] && { echo "artifacts: no branch"; return 2; }
  [ "$rc" = 0 ] || { echo "$out"; return 1; }
  out=$("${G[@]}" fetch -q origin "+refs/heads/$B:$H" 2>&1) || { echo "$out"; return 1; }
  if [ "$("${G[@]}" log -1 --format=%s "$H")" != "[scrum $ID] artifacts" ]; then
    echo "artifacts: kept $B, its commit is not [scrum $ID] artifacts"; return 0
  fi
  rm -rf "$T/scrum"
  if "${G[@]}" cat-file -e "$H:scrum/jobs/$ID" 2>/dev/null; then
    out=$("${G[@]}" archive "$H" "scrum/jobs/$ID" 2>&1 >"$T/a.tar") || { echo "$out"; return 1; }
    out=$(tar -x -C "$T" -f "$T/a.tar" 2>&1) || { echo "$out"; return 1; }
    rm -f "$T/scrum/jobs/$ID/feature.md"
    out=$(mkdir -p "$F/jobs/$ID" && cp -R "$T/scrum/jobs/$ID/." "$F/jobs/$ID/" 2>&1) || { echo "$out"; return 1; }
  fi
  # an empty artifacts branch has nothing to copy; delete it all the same
  out=$("${G[@]}" push origin --delete "$B" 2>&1) || { echo "$out"; return 1; }
  echo "artifacts: home"
}

for N in 1 2 3; do
  R=$(try); rc=$?
  if [ "$rc" = 0 ] || [ "$rc" = 2 ]; then echo "$R"; exit 0; fi
  [ "$N" = 3 ] || sleep "${SCRUM_ARTIFACTS_PAUSE:-5}"
done
echo "artifacts: FAILED $(printf '%s' "$R" | tr '\n' ' ')"
exit 1
