#!/bin/sh
set -e

work=$1
sysroot=$2
epoch=$3
shift 3

# The bind mount only exists in the private mount namespace created by unshare.
mount --bind "$work" "$sysroot/tmp"
exec chroot "$sysroot" /usr/bin/env LC_ALL=C TZ=UTC \
    SOURCE_DATE_EPOCH="$epoch" DROIDLOOM_PAYLOAD=/tmp/payload \
    sh -ec '
        test "$(dpkg --print-architecture)" = arm64
        cd /tmp/source-package
        exec "$@"
    ' sh "$@"
