#pragma once
#include <stdlib.h>
#include <string.h>
#define GFP_KERNEL 0
#define kzalloc_obj(p) calloc(1, sizeof(p))
#define kfree(p) free(p)

static inline void *kmemdup_nul(const void *p, size_t n, int flags)
{
    (void)flags;
    char *s = malloc(n + 1);
    if (s) {
        memcpy(s, p, n);
        s[n] = 0;
    }
    return s;
}
