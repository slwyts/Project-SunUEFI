#define main PianoReplayMain
#include "piano-touch-view.c"
#undef main

int main(void)
{
    int descriptors[2];
    struct input_event event;
    if (pipe(descriptors)) return 1;
    opt.diagnostics = 5;
    ui.fd = descriptors[1];
    diag.sequence = 27;
    diag.timestamp_ns = boot_ns();
    ui_report(0);
    if (read(descriptors[0], &event, sizeof(event)) != sizeof(event) ||
        event.type != EV_SYN || event.code != SYN_REPORT ||
        diag.input_attempts != 1 || diag.input_frames != 1 ||
        diag.input_sequence != 27 || diag.input_age_count != 1 ||
        diag.input_complete_ns < diag.timestamp_ns || st.ui_write_errors) return 2;
    close(descriptors[0]); close(descriptors[1]); ui.fd = -1;
    ui_report(0);
    return diag.input_attempts != 2 || diag.input_frames != 1 || st.ui_write_errors != 1;
}
