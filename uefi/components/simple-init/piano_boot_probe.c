// SPDX-License-Identifier: LGPL-3.0-or-later
// Standardized multi-OS UEFI boot partition detector and deduplicator.
#include <ctype.h>
#include <string.h>
#include "piano_boot_probe.h"

void piano_probe_state_init(piano_probe_state *state) {
    if (!state) return;
    memset(state, 0, sizeof(*state));
}

void piano_probe_normalize_path(const char *path, char *out, size_t out_size) {
    size_t w = 0;
    bool prev_slash = false;
    if (!out || out_size == 0) return;
    out[0] = '\0';
    if (!path || !*path) return;
    for (size_t i = 0; path[i] && w + 1 < out_size; ++i) {
        unsigned char c = (unsigned char)path[i];
        if (c == '\\' || c == '/') {
            if (prev_slash) continue;
            out[w++] = '/';
            prev_slash = true;
        } else {
            out[w++] = (char)tolower(c);
            prev_slash = false;
        }
    }
    if (w > 1 && out[w - 1] == '/') --w;
    out[w] = '\0';
}

void piano_probe_canonical_part_id(
    const char *part_uuid,
    const char *fs_uuid,
    const char *vol_id,
    char *out,
    size_t out_size
) {
    const char *src = NULL;
    size_t w = 0;
    if (!out || out_size == 0) return;
    out[0] = '\0';
    if (part_uuid && *part_uuid) src = part_uuid;
    else if (fs_uuid && *fs_uuid) src = fs_uuid;
    else if (vol_id && *vol_id) src = vol_id;
    else return;
    while (*src && isspace((unsigned char)*src)) ++src;
    for (; *src && w + 1 < out_size; ++src) {
        out[w++] = (char)tolower((unsigned char)*src);
    }
    while (w > 0 && isspace((unsigned char)out[w - 1])) --w;
    out[w] = '\0';
}

bool piano_probe_is_seen(
    const piano_probe_state *state,
    const char *part_id,
    const char *efi_path
) {
    char norm[PIANO_PROBE_PATH_LEN];
    if (!state || !part_id || !*part_id || !efi_path || !*efi_path) return false;
    piano_probe_normalize_path(efi_path, norm, sizeof(norm));
    if (!norm[0]) return false;
    for (size_t i = 0; i < state->seen_count; ++i) {
        if (strcmp(state->seen[i].part_id, part_id) == 0 &&
            strcmp(state->seen[i].norm_path, norm) == 0) {
            return true;
        }
    }
    return false;
}

bool piano_probe_mark_seen(
    piano_probe_state *state,
    const char *part_id,
    const char *efi_path
) {
    char norm[PIANO_PROBE_PATH_LEN];
    if (!state || !part_id || !*part_id || !efi_path || !*efi_path) return false;
    piano_probe_normalize_path(efi_path, norm, sizeof(norm));
    if (!norm[0]) return false;
    for (size_t i = 0; i < state->seen_count; ++i) {
        if (strcmp(state->seen[i].part_id, part_id) == 0 &&
            strcmp(state->seen[i].norm_path, norm) == 0) {
            return false;
        }
    }
    if (state->seen_count < PIANO_PROBE_MAX_SEEN) {
        piano_probe_seen_entry *slot = &state->seen[state->seen_count++];
        strncpy(slot->part_id, part_id, sizeof(slot->part_id) - 1);
        slot->part_id[sizeof(slot->part_id) - 1] = '\0';
        strncpy(slot->norm_path, norm, sizeof(slot->norm_path) - 1);
        slot->norm_path[sizeof(slot->norm_path) - 1] = '\0';
    }
    return true;
}

static bool macos_part_seen(const piano_probe_state *state, const char *part_id) {
    if (!state || !part_id || !*part_id) return false;
    for (size_t i = 0; i < state->macos_part_count; ++i) {
        if (strcmp(state->macos_parts[i], part_id) == 0) return true;
    }
    return false;
}

static void mark_macos_part(piano_probe_state *state, const char *part_id) {
    if (!state || !part_id || !*part_id) return;
    if (macos_part_seen(state, part_id)) return;
    if (state->macos_part_count < PIANO_PROBE_MAX_SEEN) {
        char *dst = state->macos_parts[state->macos_part_count++];
        strncpy(dst, part_id, PIANO_PROBE_PART_LEN - 1);
        dst[PIANO_PROBE_PART_LEN - 1] = '\0';
    }
}

bool piano_probe_scan_standard_volume(
    piano_probe_state *state,
    const char *part_id,
    bool probe_windows,
    bool probe_macos,
    piano_probe_exists_fn exists_fn,
    piano_probe_emit_fn emit_fn,
    void *ctx
) {
    bool found = false;
    if (!state || !part_id || !*part_id || !exists_fn || !emit_fn) return false;

    // 1. Windows (WOA): fixed path \EFI\Microsoft\Boot\bootmgfw.efi
    if (probe_windows &&
        !piano_probe_is_seen(state, part_id, PIANO_PROBE_WINDOWS_PATH) &&
        exists_fn(ctx, PIANO_PROBE_WINDOWS_PATH)) {
        piano_probe_target win = {
            .title = "Boot Windows",
            .icon = "@distributor-logo-windows",
            .efi_path = PIANO_PROBE_WINDOWS_PATH,
            .order = PIANO_PROBE_ORDER_WINDOWS,
            .handoff_cleanup = true,
        };
        if (emit_fn(ctx, &win, state->next_id)) {
            piano_probe_mark_seen(state, part_id, PIANO_PROBE_WINDOWS_PATH);
            state->next_id++;
            found = true;
        }
    }

    // 2. macOS (UniXNU):
    //    - Primary fixed path: \EFI\UniXNU\DarwinBoot.efi
    //    - Community MACOS_ESP layout: \DarwinBoot.efi or \EFI\BOOT\DarwinBoot.efi
    //      on a partition that also carries unixnu.toml.
    if (probe_macos && !macos_part_seen(state, part_id)) {
        const char *macos_path = NULL;
        if (exists_fn(ctx, PIANO_PROBE_MACOS_PRIMARY_PATH)) {
            macos_path = PIANO_PROBE_MACOS_PRIMARY_PATH;
        } else {
            bool has_toml = exists_fn(ctx, PIANO_PROBE_MACOS_CONFIG_ROOT) ||
                            exists_fn(ctx, PIANO_PROBE_MACOS_CONFIG_DIR);
            if (has_toml) {
                if (exists_fn(ctx, PIANO_PROBE_MACOS_ROOT_PATH)) {
                    macos_path = PIANO_PROBE_MACOS_ROOT_PATH;
                } else if (exists_fn(ctx, PIANO_PROBE_MACOS_FALLBACK_PATH)) {
                    macos_path = PIANO_PROBE_MACOS_FALLBACK_PATH;
                }
            }
        }
        if (macos_path && !piano_probe_is_seen(state, part_id, macos_path)) {
            piano_probe_target mac = {
                .title = "Boot macOS",
                .icon = "@distributor-logo-mac",
                .efi_path = macos_path,
                .order = PIANO_PROBE_ORDER_MACOS,
                .handoff_cleanup = true,
            };
            if (emit_fn(ctx, &mac, state->next_id)) {
                piano_probe_mark_seen(state, part_id, macos_path);
                mark_macos_part(state, part_id);
                state->next_id++;
                found = true;
            }
        }
    }

    return found;
}
