#pragma once
#include <errno.h>
#include <linux/types.h>

struct device {
    int unused;
};

struct firmware {
    const u8 *data;
    size_t size;
};

static inline int request_firmware_direct(const struct firmware **f, const char *name,
                                          struct device *dev)
{
    (void)f;
    (void)name;
    (void)dev;
    return -ENOENT;
}

static inline void release_firmware(const struct firmware *f)
{
    (void)f;
}
