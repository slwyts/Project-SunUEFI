#pragma once
#include <stdlib.h>

static inline void sort(void *base, size_t count, size_t size,
                        int (*compare)(const void *, const void *),
                        void (*swap)(void *, void *, int))
{
    (void)swap;
    qsort(base, count, size, compare);
}
