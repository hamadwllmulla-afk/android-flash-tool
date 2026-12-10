#!/bin/bash
# Build double-clickable macOS apps and a zip for the GitHub release.
#
#   bash packaging/make_apps.sh
#
# Output: dist/Android Flash.app, dist/D2 Rescue.app, dist/Android-Flash-macOS.zip
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
VERSION="0.1.2"

rm -rf "$DIST/Android Flash.app" "$DIST/D2 Rescue.app"
mkdir -p "$DIST"

make_app() {
  local name="$1" exe="$2" bundle_id="$3" gui="$4"
  shift 4
  local app="$DIST/$name.app"
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

  cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$name</string>
  <key>CFBundleDisplayName</key><string>$name</string>
  <key>CFBundleIdentifier</key><string>$bundle_id</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>$exe</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.utilities</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

  cat > "$app/Contents/MacOS/$exe" <<LAUNCH
#!/bin/bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"
HERE="\$(cd "\$(dirname "\$0")" && pwd)"
RES="\$(cd "\$HERE/../Resources" && pwd)"
cd "\$RES" || exit 1
mkdir -p "\$HOME/Library/Logs"
PY=""
for candidate in /Library/Frameworks/Python.framework/Versions/*/bin/python3 \
                 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  [ -x "\$candidate" ] || continue
  if "\$candidate" -c "import tkinter" >/dev/null 2>&1; then PY="\$candidate"; break; fi
done
if [ -z "\$PY" ]; then
  /usr/bin/osascript -e 'display dialog "Python 3 with tkinter is required. Install it from python.org." buttons {"OK"} default button "OK"'
  exit 1
fi
exec "\$PY" "\$RES/$gui" >>"\$HOME/Library/Logs/AndroidFlash.log" 2>&1
LAUNCH

  chmod +x "$app/Contents/MacOS/$exe"
  cp "$ROOT/android_flash.py" "$app/Contents/Resources/"
  for extra in "$@"; do
    cp "$ROOT/$extra" "$app/Contents/Resources/"
  done
}

make_app "Android Flash" "AndroidFlash" "local.androidflash.tool" \
  "android_flash_gui.py" "android_flash_gui.py"
make_app "D2 Rescue" "D2Rescue" "local.androidflash.d2rescue" \
  "d2_rescue_gui.py" "d2_rescue.py" "d2_rescue_gui.py" "android_flash_gui.py"

cd "$DIST"
zip -qry "Android-Flash-macOS.zip" "Android Flash.app" "D2 Rescue.app"
echo "Built:"
ls -lh "$DIST"
