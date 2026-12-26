#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-3.0.0}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
RELEASE_DIR="$REPO_ROOT/release"
STAGE="$(mktemp -d /tmp/dunyan_deb_XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$RELEASE_DIR"
mkdir -p \
  "$STAGE/DEBIAN" \
  "$STAGE/opt/dunyan/app" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/icons/hicolor/256x256/apps"

# Copy native light shell & plain-text auditable source
cp "$SCRIPT_DIR/dunyan_linux.py" "$STAGE/opt/dunyan/dunyan_linux.py"
chmod 755 "$STAGE/opt/dunyan/dunyan_linux.py"

cp -R "$REPO_ROOT/dunyan_core" "$STAGE/opt/dunyan/app/dunyan_core"
cp -R "$REPO_ROOT/dunyan_app" "$STAGE/opt/dunyan/app/dunyan_app"
cp "$REPO_ROOT/run_dunyan.py" "$REPO_ROOT/README.md" "$REPO_ROOT/README.zh-CN.md" "$REPO_ROOT/LICENSE" "$STAGE/opt/dunyan/app/"
find "$STAGE/opt/dunyan/app" -name "__pycache__" -type d -exec rm -rf {} +
find "$STAGE/opt/dunyan/app" -name "*.pyc" -delete
find "$STAGE/opt/dunyan/app" -name ".DS_Store" -delete

# Launcher
cat > "$STAGE/usr/bin/dunyan" <<'EOF'
#!/usr/bin/env bash
exec python3 /opt/dunyan/dunyan_linux.py "$@"
EOF
chmod 755 "$STAGE/usr/bin/dunyan"

# Icon & Desktop Entry
cp "$REPO_ROOT/ui_references/00_遁言APP图标_icon.png" "$STAGE/usr/share/icons/hicolor/256x256/apps/dunyan.png"
cat > "$STAGE/usr/share/applications/dunyan.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=遁言 (Dunyan)
Comment=Zero-dependency offline classical Chinese steganographic cryptography
Exec=/usr/bin/dunyan
Icon=dunyan
Terminal=false
Categories=Utility;Security;
StartupNotify=true
EOF

# Debian control metadata
cat > "$STAGE/DEBIAN/control" <<EOF
Package: dunyan
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10)
Recommends: python3-gi, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0
Maintainer: ponydawu <zengqiang5@gmail.com>
Homepage: https://github.com/Zq1641/dunyan
Description: Zero-dependency offline classical Chinese steganographic cryptography
 Dunyan camouflages X25519 + ChaCha20-Poly1305 encrypted messages inside
 classical Chinese prose with uniform 8-palace hopping and burn-after-reading.
EOF

OUT_DEB="$RELEASE_DIR/Dunyan-v${VERSION}-Linux.deb"
rm -f "$OUT_DEB"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT_DEB"
ls -lh "$OUT_DEB"
sha256sum "$OUT_DEB"
