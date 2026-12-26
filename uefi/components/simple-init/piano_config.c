// SPDX-License-Identifier: LGPL-3.0-or-later
#if defined(PIANO_PRODUCT_GUI_PUMP) && PIANO_PRODUCT_GUI_PUMP
#include <Uefi.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <stdlib.h>
#include <string.h>
#include "confd_internal.h"
#include "logger.h"
#define TAG "config"

extern struct conf_file_hand conf_hand_conf;
static EFI_GUID vendor = {0x8674c204, 0x411e, 0x41bd, {0xa0, 0x9b, 0x32, 0xda, 0x89, 0xab, 0xd8, 0x40}};
static CHAR16 name[] = L"SimpleInitConfig";
// VariableRuntimeDxe enforces the smaller payload limit including its header.
static char saved[8192];
static UINTN saved_size;
static bool loaded;

// The writer emits flat assignments. Do not interpret includes, sections or
// deletions from a variable, or pass oversized names to the config store.
static bool valid_settings(const char *data, size_t size) {
    if (!size || data[size - 1] != '\n') return false;
    for (size_t i = 0; i < size; ) {
        size_t start = i, component = 0;
        while (data[i] && strchr(CONF_KEY_CHARS, data[i])) {
            if (data[i] == '.') {
                if (!component) return false;
                component = 0;
            } else if (++component >= sizeof(((struct conf *)0)->name)) return false;
            ++i;
        }
        if (!component || i - start >= PATH_MAX || size - i < 5 ||
            memcmp(data + i, " = ", 3) || data[i + 3] == '\n') return false;
        i += 3;
        while (data[i] != '\n') {
            if (data[i] == '\r' || !data[i]) return false;
            ++i;
        }
        ++i;
    }
    return true;
}

int confd_load_file(const char *file) {
    if (file) return conf_load_file(NULL, file);
    loaded = false;
    saved_size = sizeof(saved);
    EFI_STATUS status = gRT->GetVariable(name, &vendor, NULL, &saved_size, saved);
    if (status == EFI_NOT_FOUND) {
        saved_size = 0;
    } else {
        if (status != EFI_SUCCESS) ERET(EIO);
        if (!valid_settings(saved, saved_size)) ERET(EINVAL);
        struct conf_file_hand input = {.path = "SimpleInitConfig", .buff = saved, .len = saved_size};
        if (conf_hand_conf.load(&input) != 0) ERET(EINVAL);
    }
    loaded = true;
    conf_store_changed = false;
    return errno = 0;
}

static ssize_t append_setting(struct conf_file_hand *hand, char *data, size_t size) {
    if (!size) size = strlen(data);
    // Skip the file header and editor footer. Each setting is a single line.
    if (*data == '#' || *data == '\n') return size;
    if (hand->off > hand->len || size > hand->len - hand->off) {
        // The upstream formatter ignores callback errors. Latch overflow so
        // later writes cannot commit a partial configuration.
        hand->off = hand->len + 1;
        ERET(EFBIG);
    }
    memcpy(hand->buff + hand->off, data, size);
    hand->off += size;
    return size;
}

int confd_save_file(const char *file) {
    if (file) return conf_save_file(NULL, file);
    if (!loaded) ERET(EIO);
    if (!conf_store_changed) return errno = 0;
    struct conf_file_hand output = {.len = sizeof(saved), .write = append_setting};
    output.buff = malloc(output.len);
    if (!output.buff) ERET(ENOMEM);
    int error = 0;
    if (conf_hand_conf.save(&output) != 0) error = EIO;
    else if (output.off > output.len) error = EFBIG;
    else if (output.off && !valid_settings(output.buff, output.off)) error = EINVAL;
    else if (output.off != saved_size || memcmp(output.buff, saved, saved_size)) {
        EFI_STATUS status = gRT->SetVariable(name, &vendor,
            EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS,
            output.off, output.buff);
        if (status != EFI_SUCCESS) error = EIO;
        else {
            saved_size = output.off;
            memcpy(saved, output.buff, saved_size);
        }
    }
    free(output.buff);
    if (error) {
        tlog_warn("Could not save menu settings: %s", strerror(error));
        ERET(error);
    }
    conf_store_changed = false;
    return errno = 0;
}

int confd_init(void) {
    if (conf_include_file(NULL, "rootfs:///etc/simpleinit.static.uefi.cfg") != 0)
        tlog_warn("Could not load built-in menu settings");
    else if (confd_load_file(NULL) != 0)
        tlog_warn("Could not read menu settings, using built-in defaults");
    return 0;
}

int confd_include_file(const char *file) {
    return conf_include_file(NULL, file);
}

int confd_quit(void) {
    return 0;
}
#endif
