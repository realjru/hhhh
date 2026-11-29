#!/bin/sh
# Package hhhh for download: a universal (Apple silicon + Intel) app as a DMG and a ZIP,
# plus a Homebrew cask that points at them. The app is not notarized; the first launch needs
# Open Anyway in System Settings (README explains it).
#
#   sh scripts/package-release.sh [--url-base https://github.com/OWNER/REPO/releases/download/vVERSION]
#
# Output: dist/hhhh-<version>.dmg, dist/hhhh-<version>.zip, dist/hhhh.rb, dist/SHA256SUMS
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
URL_BASE=""
if [ "${1:-}" = "--url-base" ]; then URL_BASE="${2:?missing URL}"; fi
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/plugins/task-trace/companion.py")
DIST="$ROOT/dist"
APP="$ROOT/.runtime/desktop/hhhh.app"

sh "$ROOT/scripts/build-desktop.sh" --universal
mkdir -p "$DIST"
NAME="hhhh-$VERSION"
rm -f "$DIST/$NAME.zip" "$DIST/$NAME.dmg"

# ZIP (keeps the bundle's permissions and attributes).
/usr/bin/ditto -c -k --sequesterRsrc --keepParent "$APP" "$DIST/$NAME.zip"

# DMG with an Applications shortcut to drag onto.
STAGE=$(mktemp -d "${TMPDIR:-/tmp}/tasktrace-dmg.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
/usr/bin/ditto "$APP" "$STAGE/hhhh.app"
ln -s /Applications "$STAGE/Applications"
/usr/bin/hdiutil create -quiet -volname "hhhh $VERSION" -srcfolder "$STAGE" -format UDZO -ov "$DIST/$NAME.dmg"

cd "$DIST"
/usr/bin/shasum -a 256 "$NAME.dmg" "$NAME.zip" > SHA256SUMS
DMG_SHA=$(/usr/bin/shasum -a 256 "$NAME.dmg" | cut -d' ' -f1)

# Homebrew cask (for a tap, e.g. OWNER/homebrew-tap/Casks/hhhh.rb).
cat > hhhh.rb <<EOF
cask "hhhh" do
  version "$VERSION"
  sha256 "$DMG_SHA"

  url "${URL_BASE:-https://example.invalid/replace-with-release-url}/$NAME.dmg"
  name "hhhh"
  desc "Lightweight task cards summarizing context and status across AI sessions"
  homepage "${URL_BASE%/releases/download/*}"

  depends_on macos: :sonoma

  app "hhhh.app"

  uninstall quit: "local.tasktrace.desktop"
  zap trash: "~/Library/Application Support/TaskTrace"

  caveats <<~CAVEATS
    If macOS says it can't verify the developer the first time you open hhhh:
    macOS 15 and later: open it once, then choose System Settings → Privacy & Security → Open Anyway.
    macOS 14: right-click hhhh in Applications and choose Open.
    Or run: xattr -dr com.apple.quarantine "/Applications/hhhh.app"
    Before removing it, use Settings → Storage → Uninstall hhhh to take its hooks out of your AI tools.
  CAVEATS
end
EOF

echo "已打包：$DIST/$NAME.dmg"
echo "已打包：$DIST/$NAME.zip"
echo "Homebrew cask：$DIST/hhhh.rb"
[ -n "$URL_BASE" ] || echo "提示：发布时用 --url-base 指定下载地址，cask 里的 url 才是真实的。"
