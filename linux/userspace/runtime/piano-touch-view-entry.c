#include <stdio.h>
#include <string.h>

int piano_touch_view_main(int argc, char **argv);

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        puts("piano-touch-view: Linux Piano runtime helper; --help performs no device access."
             " Optional --diagnostics N emits touch JSON; --capture FILE saves this reader's"
             " complete raw records with --capture-seconds N (1..10, default5, max16MiB)."
             " Both default off."
             " --pen-ini ACTUAL.ini --pen-pressure-max-age-ms N enables the calibrated pen owner;"
             " add --pen-input in input mode for tablet-tool events, or --pen-json for diagnostics."
             " No pen options means no pen/HID setup.");
        return 0;
    }
    return piano_touch_view_main(argc, argv);
}
