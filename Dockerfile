# The runtime OrcaSlicer routes run in: PartCAD's Python base image, with
# OrcaSlicer in it.
#
# PartCAD runs this package's script in the `docker` sandbox wherever a
# container runtime answers, in the image `partcad.yaml` names as
# `dockerImage:`, and builds the sandbox's environment in it from
# `pythonRequirements:` -- so all this image adds is what pip cannot install.
# See PartCAD's `tools/containers/README.md`, "Base image contract".
#
# OrcaSlicer publishes Linux builds as an x86-64 AppImage, so this image is built
# for amd64 alone, from that AppImage, unpacked (no FUSE is needed to unpack
# one), with the desktop libraries it links against and a virtual display for
# its command line, which starts the toolkit even when it opens no window.
# ORCA_URL names the release asset, which ORCA_SHA256 holds the download to:
# with none, the build stops and prints the digest it got, for whoever pins the
# next version to check against the release.
#
# The one Linux build OrcaSlicer publishes is Ubuntu 24.04's, which needs glibc
# 2.38 and GCC 13's libstdc++: Debian trixie has both, and the base image for
# Python 3.11 is built on trixie (`python:3.11-slim`). Bookworm has neither, so
# the build says so rather than publish an image whose slicer cannot start.
#
# The tag it is published under is a digest of this file and the check below
# (`image-tag.sh`), and `partcad.yaml` pins that tag.

ARG PYTHON_VERSION=3.11
ARG ARCH=amd64
FROM ghcr.io/partcad/partcad-container-python:py${PYTHON_VERSION}-${ARCH}

LABEL partcad.image="1"
LABEL org.opencontainers.image.source="https://github.com/partcad/partcad-cam-orcaslicer"

ARG ORCA_VERSION=2.3.1
ARG ORCA_URL=https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v${ORCA_VERSION}/OrcaSlicer_Linux_AppImage_Ubuntu2404_V${ORCA_VERSION}.AppImage
ARG ORCA_SHA256=f199e5408914efdbbbfa4fd6752cd6ad4727209b488bc47bff9a0da5f053a701

USER root
ENV DEBIAN_FRONTEND=noninteractive

# What the AppImage does not carry: GTK and WebKitGTK (its window and its
# web views, which it loads whether or not it shows them), GL, GStreamer, and
# a display to start them on.
RUN apt-get update \
  && apt-get install --yes --no-install-recommends \
       xvfb xauth libegl1 libgl1 libglu1-mesa \
       libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 \
       "$(apt-cache show libgtk-3-0t64 >/dev/null 2>&1 && echo libgtk-3-0t64 || echo libgtk-3-0)" \
       "$(apt-cache show libwebkit2gtk-4.1-0 >/dev/null 2>&1 && echo libwebkit2gtk-4.1-0 || echo libwebkit2gtk-4.0-37)" \
  && rm -rf /var/lib/apt/lists/*

RUN set -eu; \
    [ "$(uname -m)" = "x86_64" ] || { echo "OrcaSlicer's Linux AppImage is x86-64 only" >&2; exit 1; }; \
    python3 -c 'import platform, sys; v = platform.libc_ver()[1]; tuple(map(int, v.split("."))) >= (2, 38) or sys.exit("OrcaSlicer is built for glibc 2.38 and this base image has %s: build on a trixie-based one" % v)'; \
    python3 -c 'import hashlib, os, sys, urllib.request; url, want = sys.argv[1], sys.argv[2]; blob = urllib.request.urlopen(url).read(); got = hashlib.sha256(blob).hexdigest(); want or sys.exit("ORCA_SHA256 is not pinned; %s hashes to %s: check it against the release, and pin it" % (url, got)); got == want or sys.exit("%s hashes to %s, not the pinned %s" % (url, got, want)); open("/tmp/orca.AppImage", "wb").write(blob); os.chmod("/tmp/orca.AppImage", 0o755)' \
      "${ORCA_URL}" "${ORCA_SHA256}"; \
    cd /opt && /tmp/orca.AppImage --appimage-extract >/dev/null && mv squashfs-root orcaslicer && rm /tmp/orca.AppImage; \
    [ -x /opt/orcaslicer/AppRun ] || { echo "the AppImage holds no AppRun" >&2; exit 1; }; \
    chmod -R a+rX /opt/orcaslicer; \
    printf '#!/bin/sh\n# OrcaSlicer on a virtual display: its command line starts the toolkit too.\nif [ -n "${DISPLAY:-}" ]; then exec /opt/orcaslicer/AppRun "$@"; fi\nexec xvfb-run -a /opt/orcaslicer/AppRun "$@"\n' > /usr/local/bin/orca-slicer; \
    chmod 755 /usr/local/bin/orca-slicer

ENV PARTCAD_ORCA_SLICER=/usr/local/bin/orca-slicer
ENV PARTCAD_ORCA_RESOURCES=/opt/orcaslicer/resources
ENV PC_CONTAINER_ALLOWED_COMMANDS='{"python": "/usr/local/bin/python3", "orca-slicer": "/usr/local/bin/orca-slicer"}'

# The base image's contract check, and this image's own: that OrcaSlicer slices,
# headless, with presets of its own, as the route will run it.
COPY verify_image.py /tmp/verify_image.py
RUN python3 /pc/verify.py \
  && python3 /tmp/verify_image.py \
  && rm /tmp/verify_image.py

USER pc
