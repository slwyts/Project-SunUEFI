#define main PianoTouchMain
#include "piano-touch-view.c"
#undef main

static int events[2];

static void blob(int row, int col, int rows, int cols, int value)
{
    for (int r = row; r < row + rows; r++)
        for (int c = col; c < col + cols; c++)
            delta[r * st.cols + c] = value;
}

static void points(const char *name)
{
    struct point pts[MAX_POINTS];
    int n = find_points(pts);

    printf("{\"case\":\"%s\",\"points\":[", name);
    for (int i = 0; i < n; i++)
        printf("%s{\"major\":%.2f,\"minor\":%.2f,\"palm\":%d}", i ? "," : "",
               pts[i].major_mm, pts[i].minor_mm, pts[i].palm);
    puts("]}");
}

static void report(const char *name, int active)
{
    struct input_event ev;
    int first = 1;

    ui_report(active);
    printf("{\"case\":\"%s\",\"events\":[", name);
    while (read(events[0], &ev, sizeof(ev)) == sizeof(ev)) {
        printf("%s[%u,%u,%d]", first ? "" : ",", ev.type, ev.code, ev.value);
        first = 0;
        if (ev.type == EV_SYN)
            break;
    }
    puts("]}");
}

static int frame(void)
{
    struct point pts[MAX_POINTS];
    int n = find_points(pts);

    return track(pts, n);
}

int main(void)
{
    st.rows = 40;
    st.cols = 60;
    opt.threshold = 200;
    opt.mode = MODE_INPUT;

    memset(delta, 0, sizeof(delta));
    blob(19, 29, 3, 3, 600);
    delta[20 * 60 + 30] = 1500;
    points("fingertip");

    memset(delta, 0, sizeof(delta));
    blob(19, 27, 3, 8, 600);
    delta[20 * 60 + 28] = 1500;
    delta[20 * 60 + 33] = 1400;
    points("fingers_together");

    memset(delta, 0, sizeof(delta));
    blob(10, 10, 7, 12, 800);
    delta[12 * 60 + 12] = 1200;
    delta[13 * 60 + 19] = 1100;
    blob(30, 50, 3, 3, 900);
    points("palm_and_finger");

    if (pipe(events))
        return 1;
    ui.fd = events[1];
    memset(delta, 0, sizeof(delta));
    blob(19, 29, 3, 3, 600);
    delta[20 * 60 + 30] = 1500;
    report("finger_down", frame());
    blob(16, 25, 8, 10, 600);
    delta[20 * 60 + 30] = 1500;
    report("grows_to_palm", frame());
    memset(delta, 0, sizeof(delta));
    blob(19, 29, 3, 3, 600);
    delta[20 * 60 + 30] = 1500;
    report("shrinks_still_palm", frame());
    memset(delta, 0, sizeof(delta));
    report("palm_lifted", frame());
    blob(10, 10, 7, 12, 800);
    report("palm_down", frame());
    memset(delta, 0, sizeof(delta));
    report("palm_lifted_again", frame());
    blob(19, 29, 3, 3, 600);
    delta[20 * 60 + 30] = 1500;
    report("finger_again", frame());
    report("pen_frame", release_as_palms());
    return 0;
}
