#!/usr/bin/env bash
# Build dist/Android-Flash-Windows.zip for the GitHub release.
#
#   bash packaging/make_windows_zip.sh
#
# The zip is ready to use on Windows: run setup.bat once, then double-click
# "Android Flash.bat" or "D2 Rescue.bat".
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
STAGE="$DIST/windows"
VERSION="$(grep -o 'VERSION="[0-9.]*"' "$ROOT/packaging/make_apps.sh" | head -1 | cut -d'"' -f2)"

rm -rf "$STAGE"
mkdir -p "$STAGE/tools"

for file in android_flash.py android_flash_gui.py d2_rescue.py d2_rescue_gui.py \
            README.md LICENSE; do
    cp "$ROOT/$file" "$STAGE/"
done
for file in setup.bat setup.ps1 setup-tools.bat setup-tools.ps1 \
            "Android Flash.bat" "D2 Rescue.bat" build_exe.bat; do
    cp "$ROOT/packaging/windows/$file" "$STAGE/"
done

# cmd.exe expects CRLF in batch files; PowerShell accepts it too.
python3 - "$STAGE" <<'PY'
from pathlib import Path
import sys
stage = Path(sys.argv[1])
for pattern in ("*.bat", "*.ps1"):
    for path in stage.glob(pattern):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        path.write_text(text.replace("\n", "\r\n"), encoding="utf-8", newline="")
print("converted line endings for", len(list(stage.glob("*.bat")) + list(stage.glob("*.ps1"))), "files")
PY

cat > "$STAGE/tools/README.txt" <<'TXT'
setup.bat fills this folder with:
  platform-tools\  Android fastboot and adb (from Google)
  heimdall\        Heimdall for Samsung Download mode
TXT

rm -f "$DIST/Android-Flash-Windows-Source.zip"
( cd "$STAGE" && zip -qry "$DIST/Android-Flash-Windows-Source.zip" . )
echo "Built $DIST/Android-Flash-Windows-Source.zip (version $VERSION)"
unzip -l "$DIST/Android-Flash-Windows-Source.zip" | tail -18
