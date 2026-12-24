#!/bin/sh
# PDA (Portable Document Audio): one-step installer and updater for a Project NOMAD box.
#
# Run on the NOMAD box. From the downloaded package:
#     tar xzf portable-document-audio-0.1.5.tar.gz && sudo sh portable-document-audio/install.sh
# Once PDA is published, straight from the web:
#     curl -fsSL https://raw.githubusercontent.com/OWNER/portable-document-audio/v0.1.5/install.sh | sudo sh
#
# It gets the PDA image (builds it from this folder, or pulls PDA_IMAGE when set), then adds PDA
# to NOMAD as a custom app through NOMAD's own API, the same call the "Add a custom app" form
# makes. PDA then has its normal Supply Depot card with Manage, Logs, Stats, Update and Remove.
# Running it again updates an existing PDA and keeps its library.
#
# Settings (optional, as environment variables):
#   PDA_IMAGE  image to pull instead of building, e.g. ghcr.io/OWNER/portable-document-audio:0.1.5
#   PDA_PORT   port to open PDA on (default 8520)
#   PDA_CPUS   CPUs PDA may use (default: all cores)
#   NOMAD_API  NOMAD's address on this box (default http://localhost:8080)
set -eu

VERSION=0.1.5
# Set at release to the published image, e.g. ghcr.io/OWNER/portable-document-audio:0.1.5. Empty = build from this folder.
RELEASE_IMAGE=""
API="${NOMAD_API:-http://localhost:8080}"
HERE="$(cd "$(dirname "$0")" && pwd)"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nPDA install stopped: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = "0" ] || die "please run it with sudo:  sudo sh $0"
command -v docker >/dev/null || die "Docker isn't installed. Is this the NOMAD box?"
command -v curl >/dev/null || die "curl isn't installed (sudo apt install curl)."
curl -fsS -m 10 "$API/api/health" >/dev/null 2>&1 \
  || die "NOMAD isn't answering at $API. Is NOMAD running on this box?"

# Where NOMAD keeps its files on this box (normally /opt/project-nomad/storage).
STORAGE="$(docker inspect nomad_admin \
  --format '{{range .Mounts}}{{if eq .Destination "/app/storage"}}{{.Source}}{{end}}{{end}}' 2>/dev/null || true)"
STORAGE="${STORAGE:-/opt/project-nomad/storage}"
[ -d "$STORAGE" ] || die "can't find NOMAD's storage folder ($STORAGE)."

# 1. The image.
if [ -z "${PDA_IMAGE:-}" ] && [ ! -f "$HERE/Dockerfile" ] && [ -n "$RELEASE_IMAGE" ]; then
  PDA_IMAGE="$RELEASE_IMAGE"
fi
if [ -n "${PDA_IMAGE:-}" ]; then
  IMAGE="$PDA_IMAGE"
  if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    say "Downloading $IMAGE"
    docker pull "$IMAGE"
  fi
elif [ -f "$HERE/Dockerfile" ]; then
  IMAGE="portable-document-audio:$VERSION"
  say "Building $IMAGE (a few minutes the first time; needs internet once)"
  docker build -t "$IMAGE" "$HERE"
else
  die "run this from the unpacked portable-document-audio folder (no Dockerfile next to the script)."
fi

# 2. Folders. PDA's own data, plus NOMAD's books and library folders. A new NOMAD has no books folder
#    yet; it is made here so books added later show up in PDA.
mkdir -p "$STORAGE/pda" "$STORAGE/books" "$STORAGE/zim"
FOLDERS=""
for f in books zim; do
  [ -d "$STORAGE/$f" ] && FOLDERS="$FOLDERS${FOLDERS:+,}$f"
done

# 3. Add PDA to NOMAD (or update the PDA already there) through NOMAD's own API, then wait for it.
#    This step runs inside the PDA image, so the box needs nothing extra installed.
OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT
docker run --rm --network host --entrypoint python \
  -e NOMAD_API="$API" -e PDA_IMAGE="$IMAGE" -e NOMAD_STORAGE="$STORAGE" -e NOMAD_FOLDERS="$FOLDERS" \
  -e HOST_CPUS="$(nproc 2>/dev/null || echo 2)" -e PDA_CPUS="${PDA_CPUS:-}" -e PDA_PORT="${PDA_PORT:-}" \
  "$IMAGE" /app/nomad_install.py 2>&1 | tee "$OUT" | grep -v '^PORT=' || true
PORT="$(sed -n 's/^PORT=//p' "$OUT")"
[ -n "$PORT" ] || die "see the message above."

ADDR="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "PDA $VERSION is running: http://${ADDR:-this-box}:$PORT  (also in NOMAD's Supply Depot)"
