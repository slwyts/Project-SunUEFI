// SPDX-License-Identifier: LGPL-3.0-or-later
#include <Uefi.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <stdlib.h>
#include <string.h>
#include "confd_internal.h"
#include "logger.h"
#undef assert
#include <assert.h>

extern struct conf_file_hand conf_hand_conf;
extern int confd_init(void);
static char variable[8192];
static UINTN size;
static unsigned writes;
static EFI_STATUS write_status;
static CHAR16 setting[] = L"SimpleInitConfig";
static EFI_GUID vendor = {0x8674c204, 0x411e, 0x41bd, {0xa0, 0x9b, 0x32, 0xda, 0x89, 0xab, 0xd8, 0x40}};

static EFI_STATUS EFIAPI get(CHAR16 *key, EFI_GUID *guid, UINT32 *attr, UINTN *bytes, VOID *data) {
    assert(!memcmp(key, setting, sizeof(setting)) && !memcmp(guid, &vendor, sizeof(vendor)));
    if (!size) return EFI_NOT_FOUND;
    assert(*bytes >= size);
    memcpy(data, variable, size);
    *bytes = size;
    return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI set(CHAR16 *key, EFI_GUID *guid, UINT32 attr, UINTN bytes, VOID *data) {
    assert(!memcmp(key, setting, sizeof(setting)) && !memcmp(guid, &vendor, sizeof(vendor)));
    assert(attr == (EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS));
    if (write_status) return write_status;
    assert(bytes <= sizeof(variable));
    memcpy(variable, data, bytes);
    size = bytes;
    ++writes;
    return EFI_SUCCESS;
}

static EFI_RUNTIME_SERVICES services = {.GetVariable = get, .SetVariable = set};
EFI_RUNTIME_SERVICES *gRT = &services;

int logger_printf(enum log_level level, char *tag, const char *format, ...) { return 0; }
int logger_perror(enum log_level level, char *tag, const char *format, ...) { abort(); }
int conf_include_file_depth(fsh *fs, const char *path, int depth) { abort(); }
int conf_load_file(fsh *fs, const char *path) { assert(!fs && !strcmp(path, "import.cfg")); return 1; }
int conf_save_file(fsh *fs, const char *path) { assert(!fs && !strcmp(path, "export.cfg")); return 2; }
int conf_include_file(fsh *fs, const char *path) {
    assert(!fs && !strcmp(path, "rootfs:///etc/simpleinit.static.uefi.cfg"));
    FILE *fp = fopen("config/simpleinit.static.uefi.cfg", "rb");
    char defaults[16384];
    assert(fp);
    size_t bytes = fread(defaults, 1, sizeof(defaults), fp);
    assert(feof(fp));
    fclose(fp);
    struct conf_file_hand input = {.include = true, .path = "defaults.cfg", .buff = defaults, .len = bytes};
    return conf_hand_conf.load(&input);
}

int main(void) {
    assert(!confd_init() && conf_get_integer("boot.timeout", -1, 0, 0) == 5);
    assert(!conf_set_string("boot.current", strdup("poweroff"), 0, 0));
    assert(!conf_set_save("boot.current", false, 0, 0));
    assert(!confd_save_file(NULL) && !writes);
    assert(!conf_set_integer("boot.timeout", 12, 0, 0));
    assert(!confd_save_file(NULL) && writes == 1 && !errno);
    const char expected[] = "boot.timeout = 12\n";
    assert(size == sizeof(expected) - 1 && !memcmp(variable, expected, size));
    assert(!conf_del("boot", 0, 0) && !confd_quit() && !confd_init());
    assert(conf_get_integer("boot.timeout", -1, 0, 0) == 12);
    assert(!strcmp(conf_get_string("boot.default", NULL, 0, 0), "linux"));
    assert(!conf_get_string("boot.current", NULL, 0, 0));
    assert(!conf_set_integer("boot.timeout", 12, 0, 0));
    assert(!confd_save_file(NULL) && writes == 1);
    assert(confd_load_file("import.cfg") == 1 && confd_save_file("export.cfg") == 2);
    char *large = malloc(sizeof(variable) + 1);
    assert(large);
    memset(large, 'x', sizeof(variable));
    large[sizeof(variable)] = 0;
    assert(!conf_set_string("extra", large, 0, 0));
    assert(confd_save_file(NULL) < 0 && writes == 1 && conf_store_changed);
    assert(!conf_del("extra", 0, 0));
    write_status = EFI_WRITE_PROTECTED;
    assert(!conf_set_integer("boot.timeout", 9, 0, 0));
    assert(confd_save_file(NULL) < 0 && writes == 1 && conf_store_changed);
    assert(!memcmp(variable, expected, size));
    write_status = EFI_SUCCESS;
    assert(!confd_save_file(NULL) && writes == 2);
    assert(!conf_del("boot.timeout", 0, 0));
    assert(!confd_save_file(NULL) && !size && writes == 3);
    assert(!conf_set_boolean("gui.dark", true, 0, 0));
    assert(!conf_set_string("gui.background", strdup("UEFI\\menu \"1\".png"), 0, 0));
    assert(!confd_save_file(NULL) && writes == 4);
    assert(!conf_del("gui", 0, 0) && !confd_quit() && !confd_init());
    assert(conf_get_boolean("gui.dark", false, 0, 0));
    assert(!strcmp(conf_get_string("gui.background", NULL, 0, 0), "UEFI\\menu \"1\".png"));
    size = snprintf(variable, sizeof(variable), "%0256d = 1\n", 0);
    assert(confd_load_file(NULL) < 0 && confd_save_file(NULL) < 0 && writes == 4);
    size = snprintf(variable, sizeof(variable), "!include other.cfg\n");
    assert(!confd_init() && conf_get_integer("boot.timeout", -1, 0, 0) == 5);
    assert(confd_save_file(NULL) < 0 && writes == 4);
    return 0;
}
