#!/bin/sh
# Package Task Trace for download: a universal (Apple silicon + Intel) app as a DMG and a ZIP,
# plus a Homebrew cask that points at them. The app is not notarized; the first launch needs
# Open Anyway in System Settings (README explains it).
#
#   sh scripts/package-release.sh [--url-base https://github.com/OWNER/REPO/releases/download/vVERSION]
#
# Output: dist/Task-Trace-<version>.dmg, dist/Task-Trace-<version>.zip, dist/task-trace.rb, dist/SHA256SUMS
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
URL_BASE=""
if [ "${1:-}" = "--url-base" ]; then URL_BASE="${2:?missing URL}"; fi
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/plugins/task-trace/companion.py")
DIST="$ROOT/dist"
APP="$ROOT/.runtime/desktop/Task Trace.app"

sh "$ROOT/scripts/build-desktop.sh" --universal
mkdir -p "$DIST"
NAME="Task-Trace-$VERSION"
rm -f "$DIST/$NAME.zip" "$DIST/$NAME.dmg"

# ZIP (keeps the bundle's permissions and attributes).
/usr/bin/ditto -c -k --sequesterRsrc --keepParent "$APP" "$DIST/$NAME.zip"

# DMG with an Applications shortcut to drag onto.
STAGE=$(mktemp -d "${TMPDIR:-/tmp}/tasktrace-dmg.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
/usr/bin/ditto "$APP" "$STAGE/Task Trace.app"
ln -s /Applications "$STAGE/Applications"
/usr/bin/hdiutil create -quiet -volname "Task Trace $VERSION" -srcfolder "$STAGE" -format UDZO -ov "$DIST/$NAME.dmg"

cd "$DIST"
/usr/bin/shasum -a 256 "$NAME.dmg" "$NAME.zip" > SHA256SUMS
DMG_SHA=$(/usr/bin/shasum -a 256 "$NAME.dmg" | cut -d' ' -f1)

# Homebrew cask (for a tap, e.g. OWNER/homebrew-tap/Casks/task-trace.rb).
cat > task-trace.rb <<EOF
cask "task-trace" do
  version "$VERSION"
  sha256 "$DMG_SHA"

  url "${URL_BASE:-https://example.invalid/replace-with-release-url}/$NAME.dmg"
  name "Task Trace"
  desc "Local task cards for AI coding sessions across tools"
  homepage "${URL_BASE%/releases/download/*}"

  depends_on macos: ">= :sonoma"

  app "Task Trace.app"

  uninstall quit: "local.tasktrace.desktop"
  zap trash: "~/Library/Application Support/TaskTrace"

  caveats <<~CAVEATS
    If macOS says it can't verify the developer the first time you open Task Trace:
    macOS 15 and later: open it once, then choose System Settings → Privacy & Security → Open Anyway.
    macOS 14: right-click Task Trace in Applications and choose Open.
    Or run: xattr -dr com.apple.quarantine "/Applications/Task Trace.app"
    Before removing it, use Settings → Storage → Uninstall Task Trace to take its hooks out of your AI tools.
  CAVEATS
end
EOF

echo "已打包：$DIST/$NAME.dmg"
echo "已打包：$DIST/$NAME.zip"
echo "Homebrew cask：$DIST/task-trace.rb"
[ -n "$URL_BASE" ] || echo "提示：发布时用 --url-base 指定下载地址，cask 里的 url 才是真实的。"
