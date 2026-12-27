"""Verify standardized runtime multi-OS UEFI boot detection, dedup, handoff, and zero-regression."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))

HARNESS_C = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "piano_boot_probe.h"

typedef struct {
    const char *files[16];
    size_t file_count;
    struct {
        char title[64];
        char icon[64];
        char path[128];
        int order;
        int id;
        bool handoff_cleanup;
    } emitted[16];
    size_t emitted_count;
} fake_vol;

static bool fake_exists(void *ctx, const char *path) {
    fake_vol *v = ctx;
    char want[PIANO_PROBE_PATH_LEN];
    char have[PIANO_PROBE_PATH_LEN];
    piano_probe_normalize_path(path, want, sizeof(want));
    for (size_t i = 0; i < v->file_count; ++i) {
        piano_probe_normalize_path(v->files[i], have, sizeof(have));
        if (strcmp(want, have) == 0) return true;
    }
    return false;
}

static bool fake_emit(void *ctx, const piano_probe_target *target, int id) {
    fake_vol *v = ctx;
    assert(v->emitted_count < 16);
    size_t idx = v->emitted_count++;
    strncpy(v->emitted[idx].title, target->title, sizeof(v->emitted[idx].title) - 1);
    strncpy(v->emitted[idx].icon, target->icon, sizeof(v->emitted[idx].icon) - 1);
    strncpy(v->emitted[idx].path, target->efi_path, sizeof(v->emitted[idx].path) - 1);
    v->emitted[idx].order = target->order;
    v->emitted[idx].id = id;
    v->emitted[idx].handoff_cleanup = target->handoff_cleanup;
    return true;
}

static void test_shared_esp_and_dedup(void) {
    piano_probe_state st;
    piano_probe_state_init(&st);

    char pid[PIANO_PROBE_PART_LEN];
    piano_probe_canonical_part_id("  A1B2-C3D4  ", "fs-1", "vol-1", pid, sizeof(pid));
    assert(strcmp(pid, "a1b2-c3d4") == 0);

    // Partition has Windows + primary macOS + community MACOS_ESP root DarwinBoot.efi + unixnu.toml.
    fake_vol v = {
        .files = {
            "/EFI/Microsoft/Boot/bootmgfw.efi",
            "/EFI/UniXNU/DarwinBoot.efi",
            "/DarwinBoot.efi",
            "/unixnu.toml",
        },
        .file_count = 4,
    };
    assert(piano_probe_scan_standard_volume(&st, pid, true, true, fake_exists, fake_emit, &v));
    assert(v.emitted_count == 2);
    assert(strcmp(v.emitted[0].title, "Boot Windows") == 0);
    assert(v.emitted[0].order == PIANO_PROBE_ORDER_WINDOWS);
    assert(v.emitted[0].handoff_cleanup == true);
    assert(strcmp(v.emitted[1].title, "Boot macOS") == 0);
    assert(strcmp(v.emitted[1].path, "/EFI/UniXNU/DarwinBoot.efi") == 0);
    assert(v.emitted[1].order == PIANO_PROBE_ORDER_MACOS);
    assert(v.emitted[1].handoff_cleanup == true);

    // Scanning the exact same PARTUUID again (duplicate volume handle) must emit 0 new items.
    assert(!piano_probe_scan_standard_volume(&st, pid, true, true, fake_exists, fake_emit, &v));
    assert(v.emitted_count == 2);
}

static void test_separate_woa_and_macos_esp_with_toml(void) {
    piano_probe_state st;
    piano_probe_state_init(&st);

    // Separate WOA_ESP
    fake_vol woa = { .files = { "\\EFI\\Microsoft\\Boot\\BOOTMGFW.EFI" }, .file_count = 1 };
    assert(piano_probe_scan_standard_volume(&st, "woa-part-uuid", true, true, fake_exists, fake_emit, &woa));
    assert(woa.emitted_count == 1);
    assert(strcmp(woa.emitted[0].title, "Boot Windows") == 0);

    // Bare /DarwinBoot.efi WITHOUT unixnu.toml must NOT be detected as macOS.
    fake_vol bare = { .files = { "/DarwinBoot.efi" }, .file_count = 1 };
    assert(!piano_probe_scan_standard_volume(&st, "bare-part-uuid", true, true, fake_exists, fake_emit, &bare));
    assert(bare.emitted_count == 0);

    // Community MACOS_ESP with /unixnu.toml + /DarwinBoot.efi MUST be detected.
    fake_vol mac = { .files = { "/unixnu.toml", "/DarwinBoot.efi" }, .file_count = 2 };
    assert(piano_probe_scan_standard_volume(&st, "macos-part-uuid", true, true, fake_exists, fake_emit, &mac));
    assert(mac.emitted_count == 1);
    assert(strcmp(mac.emitted[0].title, "Boot macOS") == 0);
    assert(strcmp(mac.emitted[0].path, "/DarwinBoot.efi") == 0);
    assert(mac.emitted[0].handoff_cleanup == true);

    // Empty / Linux-only ESP emits nothing (strictly additive / hidden when absent).
    fake_vol linux_only = { .files = { "/EFI/BOOT/BOOTAA64.EFI" }, .file_count = 1 };
    assert(!piano_probe_scan_standard_volume(&st, "linux-part-uuid", true, true, fake_exists, fake_emit, &linux_only));
    assert(linux_only.emitted_count == 0);
}

static void test_config_disable_flags_and_fallback_part_id(void) {
    piano_probe_state st;
    piano_probe_state_init(&st);

    char pid[PIANO_PROBE_PART_LEN];
    piano_probe_canonical_part_id("", "FS-UUID-1", "vol-9", pid, sizeof(pid));
    assert(strcmp(pid, "fs-uuid-1") == 0);
    piano_probe_canonical_part_id("", "", "VOL-9", pid, sizeof(pid));
    assert(strcmp(pid, "vol-9") == 0);

    fake_vol both = {
        .files = { "/EFI/Microsoft/Boot/bootmgfw.efi", "/EFI/UniXNU/DarwinBoot.efi" },
        .file_count = 2,
    };
    assert(!piano_probe_scan_standard_volume(&st, pid, false, false, fake_exists, fake_emit, &both));
    assert(both.emitted_count == 0);

    assert(piano_probe_scan_standard_volume(&st, pid, false, true, fake_exists, fake_emit, &both));
    assert(both.emitted_count == 1);
    assert(strcmp(both.emitted[0].title, "Boot macOS") == 0);
}

int main(void) {
    test_shared_esp_and_dedup();
    test_separate_woa_and_macos_esp_with_toml();
    test_config_disable_flags_and_fallback_part_id();
    return 0;
}
'''


class MultiOsBootProbeTests(unittest.TestCase):
    def test_probe_c_logic_on_host(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            harness = Path(folder) / 'harness.c'
            exe = Path(folder) / 'probe_test'
            harness.write_text(HARNESS_C)
            subprocess.run(
                [
                    'cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined',
                    '-I' + str(ROOT / 'uefi/components/simple-init'),
                    str(ROOT / 'uefi/components/simple-init/piano_boot_probe.c'),
                    str(harness),
                    '-o', str(exe),
                ],
                check=True,
                timeout=60,
            )
            subprocess.run(
                [str(exe)],
                check=True,
                timeout=10,
                env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'},
            )

    def test_zero_regression_static_config_and_wiring(self):
        cfg = (ROOT / 'config/simpleinit.static.uefi.cfg').read_text()
        self.assertIn('boot.default = "linux"', cfg)
        self.assertIn('boot.uefi_probe = true', cfg)
        self.assertIn('boot.probe.windows = true', cfg)
        self.assertIn('boot.probe.macos = true', cfg)
        self.assertIn('boot.configs.linux {', cfg)
        self.assertIn('boot.configs.android {', cfg)
        # Strictly additive: no static placeholder Windows/macOS entries.
        self.assertNotIn('boot.configs.windows', cfg)
        self.assertNotIn('boot.configs.macos', cfg)

        patch_path = ROOT / 'patches/firmware/simple-init/3d66a6e/0002-product-ui.patch'
        patch_text = patch_path.read_text()
        for sym in (
            'piano_probe_scan_standard_volume',
            'piano_probe_canonical_part_id',
            'boot.probe.windows',
            'boot.probe.macos',
            'handoff_cleanup',
            'piano_efi_handoff_prepare()',
            'piano_boot_probe.c',
            'piano_efi_handoff.c',
        ):
            self.assertIn(sym, patch_text)
        si_dir = ROOT / 'upstream/simple-init'
        if (si_dir / '.git').exists():
            res = subprocess.run(
                ['git', 'apply', '--check', str(patch_path)],
                cwd=si_dir, capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)

        handoff_c = (ROOT / 'uefi/components/simple-init/piano_efi_handoff.c').read_text()
        for sym in (
            'ReleaseInputDevices',
            'QuiesceTouchSmmuFromBaseline',
            'FlushGopFramebuffer',
            'PIANO_VISOR_SMMU_BASE',
            'PIANO_TOUCH_SMMU_SID_GPI1',
            'PIANO_TOUCH_SMMU_SID_QUP1_ALT',
            'WriteBackDataCacheRange',
            'gEfiGraphicsOutputProtocolGuid',
        ):
            self.assertIn(sym, handoff_c)


if __name__ == '__main__':
    unittest.main()
