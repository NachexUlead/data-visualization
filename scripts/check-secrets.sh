#!/usr/bin/env bash
# Scan source snapshots only; never mount .env, credentials, or the results volume.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# .gitignore does not remove files that have already been staged.
mapfile -d '' -t ignored < <(git ls-files -z | git check-ignore --no-index --stdin -z || true)
if ((${#ignored[@]})); then
  printf 'ERROR: hay archivos preparados para Git que deberían estar excluidos:\n' >&2
  printf '  %s\n' "${ignored[@]}" >&2
  exit 1
fi

scan_temp=$(mktemp -d)
trap 'rm -rf -- "$scan_temp"' EXIT
mkdir "$scan_temp/staged" "$scan_temp/working"
git checkout-index --all --prefix="$scan_temp/staged/"
# Include new source files while respecting Git exclusions. No raw diff is printed.
git ls-files --cached --others --exclude-standard -z | tar --null --ignore-failed-read -T - -cf - | tar -xf - -C "$scan_temp/working"

for snapshot in staged working; do
  printf 'Analizando %s (secretos redactados, contenedor sin red)…\n' "$snapshot"
  docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    -v "$scan_temp/$snapshot:/scan:ro" \
    -v "$PWD/.gitleaks.toml:/rules.toml:ro" \
    zricethezav/gitleaks:v8.24.2 dir /scan --config /rules.toml --redact=100 --no-banner
done
