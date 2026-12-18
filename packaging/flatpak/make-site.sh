#!/bin/sh
# Assemble the GitHub Pages site for the Flatpak repository.
# Usage: make-site.sh REPO_DIR PUBLIC_KEY.gpg OUT_DIR BASE_URL
set -eu
repo=$1 key=$2 out=$3 base=${4%/}
app=io.github.cooties116.odyssey-ctl
gpgkey=$(base64 -w0 "$key")

rm -rf "$out"
mkdir -p "$out"
cp -r "$repo" "$out/repo"

cat > "$out/odyssey-ctl.flatpakrepo" <<EOR
[Flatpak Repo]
Title=odyssey-ctl
Url=$base/repo/
Homepage=https://github.com/cooties116/odyssey-ctl
Comment=Control Samsung Odyssey monitors from Linux
Icon=$base/icon.svg
GPGKey=$gpgkey
EOR

cat > "$out/$app.flatpakref" <<EOR
[Flatpak Ref]
Name=$app
Branch=stable
Title=Odyssey monitor control
Url=$base/repo/
RuntimeRepo=https://dl.flathub.org/repo/flathub.flatpakrepo
SuggestRemoteName=odyssey-ctl
IsRuntime=false
GPGKey=$gpgkey
EOR

cp "$(dirname "$0")/../$app.svg" "$out/icon.svg"
cat > "$out/index.html" <<EOR
<!doctype html>
<meta charset="utf-8">
<title>odyssey-ctl Flatpak repository</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:46em;margin:3em auto;padding:0 1em}
code,pre{background:#f2f2f2;border-radius:4px;padding:.1em .3em}pre{padding:.8em}</style>
<h1><img src="icon.svg" width="48" style="vertical-align:middle"> odyssey-ctl</h1>
<p>Control Samsung Odyssey monitors (PBP/PIP, picture, lighting) from Linux.
Project page: <a href="https://github.com/cooties116/odyssey-ctl">github.com/cooties116/odyssey-ctl</a></p>
<h2>Install</h2>
<p><a href="$app.flatpakref">Open the install file</a> with your software centre (Discover, GNOME Software), or run:</p>
<pre>flatpak install --user $base/$app.flatpakref</pre>
<p>Updates then arrive with your other Flatpak updates. The one-time I2C setup
described on the project page is still needed.</p>
EOR
touch "$out/.nojekyll"
echo "site written to $out"
