#include <stdio.h>
#include <string.h>

int piano_pd_locator_main(void);

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        puts("piano-pd-locator: Linux Piano runtime helper; --help performs no device access.");
        return 0;
    }
    if (argc != 1) {
        fputs("Use --help or no arguments.\n", stderr);
        return 2;
    }
    return piano_pd_locator_main();
}
