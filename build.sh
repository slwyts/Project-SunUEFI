#!/usr/bin/env bash
set -euo pipefail
sunuefi_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$sunuefi_root"
command="${1:-help}"
if (($#)); then shift; fi
case "$command" in
  sources) python3 tools/prepare_sources.py "$@" ;;
  check) python3 tools/check_host.py --group portable "$@" ;;
  uefi) make uefi ;;
  trampoline) python3 tools/package_product_trampoline.py "$@" ;;
  module) python3 tools/build_android_product_module.py "$@" ;;
  module-package) python3 tools/build_android_module.py "$@" ;;
  boot-request) python3 tools/build_boot_request.py "$@" ;;
  boot-repack) python3 tools/build_boot_repack.py "$@" ;;
  ffmpeg) python3 tools/build_ffmpeg_packages.py "$@" ;;
  steamos-rootfs) python3 tools/build_steamos_rootfs.py "$@" ;;
  nyarch-rootfs|nyarch-gnome-rootfs) python3 tools/build_nyarch_rootfs.py "$@" ;;
  arch-kde-rootfs) python3 tools/build_nyarch_rootfs.py --desktop kde "$@" ;;
  denial-os-rootfs) python3 tools/build_nyarch_rootfs.py --desktop denial-os "$@" ;;
  ubuntu-26.10-rootfs) python3 tools/build_ubuntu_rootfs.py "$@" ;;
  fedora-gnome-rootfs) python3 tools/build_fedora_rootfs.py --desktop gnome "$@" ;;
  fedora-kde-rootfs) python3 tools/build_fedora_rootfs.py --desktop kde "$@" ;;
  gsd) python3 tools/build_gsd_packages.py "$@" ;;
  gdm) python3 tools/desktop/build_gdm_packages.py "$@" ;;
  gnome-shell) python3 tools/build_gnome_shell_packages.py "$@" ;;
  gnome-control-center) python3 tools/build_control_center_packages.py "$@" ;;
  bluez) python3 tools/desktop/build_bluez_package.py "$@" ;;
  libcamera) python3 tools/desktop/build_libcamera_packages.py "$@" ;;
  droidloom-package) python3 tools/package/droidloom.py "$@" ;;
  pipewire) python3 tools/desktop/build_pipewire_packages.py "$@" ;;
  kwin) python3 tools/desktop/build_kwin_package.py "$@" ;;
  qt-multimedia) python3 tools/desktop/build_qt_multimedia_packages.py "$@" ;;
  plasma-camera) python3 tools/desktop/build_plasma_camera_package.py "$@" ;;
  libwacom) python3 tools/desktop/build_libwacom_packages.py "$@" ;;
  mutter)
    if (($#)); then
      python3 tools/build_mutter_packages.py "$@"
    else
      python3 tools/build_mutter_packages.py --sysroot build/distros/release/rootfs
    fi ;;
  linux)
    python3 tools/prepare_release_kernel.py --refresh
    python3 tools/build/kernel.py "$@"
    ;;
  linux-package) python3 tools/package/kernel.py "$@" ;;
  camera-package) python3 tools/package/camera.py "$@" ;;
  keyboard-auth-package) python3 tools/package/keyboard_auth.py "$@" ;;
  mesa) python3 tools/build/arch_mesa.py "$@" ;;
  sensors) python3 tools/build/sensors.py "$@" ;;
  display-calibration) python3 tools/display/build_output_color.py "$@" ;;
  bsp)
    python3 tools/package_bsp.py "$@" ;;
  repo)
    if [[ "${1:-}" == products ]]; then
      shift
      python3 tools/repo/products.py "$@"
    else
      python3 tools/repo/publish.py "$@"
    fi ;;
  rootfs)
    python3 tools/assemble_rootfs.py "$@" ;;
  release-rootfs)
    sunuefi_release_source="$(python3 tools/build/kernel_worktree.py)"
    python3 tools/build_release_rootfs.py --kernel artifacts/kernels/release \
      --source "$sunuefi_release_source" --kernel-build build/kernels/release \
      --output build/distros/release --execute "$@" ;;
  package|esp)
    if [[ "$command" == esp ]]; then set -- --esp-only "$@"; fi
    python3 tools/package/release.py "$@"
    ;;
  all)
    "$0" sources
    "$0" uefi
    "$0" module
    "$0" linux
    "$0" release-rootfs
    "$0" package "$@"
    ;;
  install) python3 tools/install_piano.py "$@" ;;
  installer) python3 tools/export_installer.py "$@" ;;
  help|-h|--help)
    printf '%s\n' 'Usage: ./build.sh sources|check|uefi|trampoline|module|module-package|boot-request|boot-repack|linux|linux-package|camera-package|keyboard-auth-package|mesa|sensors|display-calibration|ffmpeg|gsd|gdm|gnome-shell|gnome-control-center|bluez|libcamera|droidloom-package|pipewire|kwin|qt-multimedia|plasma-camera|libwacom|mutter|bsp|repo|rootfs|release-rootfs|ubuntu-26.10-rootfs|fedora-gnome-rootfs|fedora-kde-rootfs|nyarch-gnome-rootfs|arch-kde-rootfs|denial-os-rootfs|steamos-rootfs|package|all|installer|install' \
      'Full builds need the documented builder environment; rootfs/Mesa/sensors run in a root ARM64 build container.' \
      'release-rootfs reads its kernel source worktree from build/release/source-manifest.json.' \
      'Building never partitions or flashes a tablet. install is a separate explicit command.' ;;
  *) printf 'Unknown command: %s\n' "$command" >&2; exit 2 ;;
esac
