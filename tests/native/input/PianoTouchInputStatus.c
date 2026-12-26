#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
FILE *__real_fopen(const char *, const char *);
FILE *__wrap_fopen(const char *path, const char *mode)
{
    if (!strcmp(path, "/proc/nvt_thp_status")) {
        const char *status = "kernel_input: enabled\n";
        FILE *stream = tmpfile();
        if (!stream) abort();
        fputs(status, stream);
        rewind(stream);
        return stream;
    }
    return __real_fopen(path, mode);
}
