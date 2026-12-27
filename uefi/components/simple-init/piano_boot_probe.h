// SPDX-License-Identifier: LGPL-3.0-or-later
#pragma once

#include <stdbool.h>
#include <stddef.h>

#define PIANO_PROBE_MAX_SEEN 64
#define PIANO_PROBE_PART_LEN 128
#define PIANO_PROBE_PATH_LEN 256

#define PIANO_PROBE_WINDOWS_PATH "/EFI/Microsoft/Boot/bootmgfw.efi"
#define PIANO_PROBE_MACOS_PRIMARY_PATH "/EFI/UniXNU/DarwinBoot.efi"
#define PIANO_PROBE_MACOS_ROOT_PATH "/DarwinBoot.efi"
#define PIANO_PROBE_MACOS_FALLBACK_PATH "/EFI/BOOT/DarwinBoot.efi"
#define PIANO_PROBE_MACOS_CONFIG_ROOT "/unixnu.toml"
#define PIANO_PROBE_MACOS_CONFIG_DIR "/EFI/UniXNU/unixnu.toml"

#define PIANO_PROBE_ORDER_WINDOWS 20
#define PIANO_PROBE_ORDER_MACOS 25
#define PIANO_PROBE_ORDER_OTHER 30

typedef struct piano_probe_seen_entry {
    char part_id[PIANO_PROBE_PART_LEN];
    char norm_path[PIANO_PROBE_PATH_LEN];
} piano_probe_seen_entry;

typedef struct piano_probe_state {
    piano_probe_seen_entry seen[PIANO_PROBE_MAX_SEEN];
    size_t seen_count;
    char macos_parts[PIANO_PROBE_MAX_SEEN][PIANO_PROBE_PART_LEN];
    size_t macos_part_count;
    int next_id;
} piano_probe_state;

typedef struct piano_probe_target {
    const char *title;
    const char *icon;
    const char *efi_path;
    int order;
    bool handoff_cleanup;
} piano_probe_target;

typedef bool (*piano_probe_exists_fn)(void *ctx, const char *path);
typedef bool (*piano_probe_emit_fn)(
    void *ctx,
    const piano_probe_target *target,
    int id
);

void piano_probe_state_init(piano_probe_state *state);
void piano_probe_normalize_path(const char *path, char *out, size_t out_size);
void piano_probe_canonical_part_id(
    const char *part_uuid,
    const char *fs_uuid,
    const char *vol_id,
    char *out,
    size_t out_size
);
bool piano_probe_mark_seen(
    piano_probe_state *state,
    const char *part_id,
    const char *efi_path
);
bool piano_probe_is_seen(
    const piano_probe_state *state,
    const char *part_id,
    const char *efi_path
);
bool piano_probe_scan_standard_volume(
    piano_probe_state *state,
    const char *part_id,
    bool probe_windows,
    bool probe_macos,
    piano_probe_exists_fn exists_fn,
    piano_probe_emit_fn emit_fn,
    void *ctx
);
