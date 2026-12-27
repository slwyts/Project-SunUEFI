# SunUEFI: Frame assumes its client has already been installed by SteamVR.
# Use the launcher's own bootstrap functions for an ordinary first login.
if ! check_bootstrap "$LAUNCHSTEAMDIR" "$*"; then
    install_bootstrap "$DEFAULTSTEAMDIR"
fi
ln -fns "$LAUNCHSTEAMDIR" "$STEAMCONFIG/root"
ln -fns "$LAUNCHSTEAMDIR/linuxarm64" "$STEAMCONFIG/sdkarm64"
export LD_LIBRARY_PATH="$LAUNCHSTEAMDIR/$LAUNCHSTEAMPLATFORM${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
cd "$LAUNCHSTEAMDIR"
mkdir -p logs
while :; do
    status=0
    "$LAUNCHSTEAMDIR/$LAUNCHSTEAMPLATFORM/steam" "$@" >>logs/console-linux.txt 2>&1 || status=$?
    [ "$status" = 42 ] || exit "$status"
done
