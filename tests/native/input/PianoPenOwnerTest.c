#include "piano-pen-owner.c"
#include <sys/socket.h>

struct piano_pen_core {
    int unused;
};
static struct piano_pen_core core;

struct piano_pen_core *piano_pen_core_create(const char *i, int v, enum piano_pen_orientation o,
                                             uint64_t a, char *e, size_t n)
{
    (void)i;
    (void)v;
    (void)o;
    (void)a;
    (void)e;
    (void)n;
    return &core;
}

void piano_pen_core_destroy(struct piano_pen_core *c)
{
    (void)c;
}

void piano_pen_core_reset(struct piano_pen_core *c)
{
    (void)c;
}

int piano_pen_core_info(const struct piano_pen_core *c, struct piano_pen_info *i)
{
    (void)c;
    memset(i, 0, sizeof(*i));
    i->x_max = 213599;
    i->y_max = 319999;
    i->pressure_max = 16383;
    i->tilt_min = -60;
    i->tilt_max = 60;
    return 0;
}

int piano_pen_core_report5(struct piano_pen_core *c, const uint8_t *r, size_t b, uint64_t t,
                           char *e, size_t n)
{
    (void)c;
    (void)r;
    (void)b;
    (void)t;
    (void)e;
    (void)n;
    return 0;
}

int piano_pen_core_process29(struct piano_pen_core *c, const uint8_t *r, size_t b, uint64_t t,
                             struct piano_pen_output *o, char *e, size_t n)
{
    (void)c;
    (void)r;
    (void)b;
    (void)t;
    (void)o;
    (void)e;
    (void)n;
    return 0;
}

static struct piano_pen_owner *owner;
static int hid[2], events[2];

static void dump(const char *name)
{
    struct input_event ev;
    int first = 1;
    printf("{\"case\":\"%s\",\"events\":[", name);
    while (read(events[0], &ev, sizeof(ev)) == sizeof(ev)) {
        printf("%s[%u,%u,%d]", first ? "" : ",", ev.type, ev.code, ev.value);
        first = 0;
    }
    puts("]}");
}

static void report2(uint8_t value)
{
    uint8_t report[2] = {2, value};
    if (write(hid[1], report, sizeof(report)) != sizeof(report))
        exit(2);
    piano_pen_owner_read_hid(owner, POLLIN);
}

static void range(int in)
{
    struct piano_pen_output out = {.valid = in ? PIANO_PEN_COORDINATES_VALID : 0};
    if (piano_pen_owner_input_report(owner, &out, 3, in, 0, in ? 1000 : 0, in ? 1000 : 0))
        exit(3);
}

int main(void)
{
    owner = piano_pen_owner_create("unused", NULL, UINT64_C(100000000));
    /* A packet socket keeps one report per read, as hidraw does. */
    if (!owner || socketpair(AF_UNIX, SOCK_SEQPACKET, 0, hid) || pipe(events) ||
        fcntl(events[0], F_SETFL, O_NONBLOCK) || fcntl(hid[0], F_SETFL, O_NONBLOCK))
        return 1;
    owner->hid_fd = hid[0];
    owner->input_fd = events[1];
    owner->area = (struct piano_pen_input_area){319999, 213599, 1339, 1310, 1};

    range(1);
    dump("enter");
    report2(0x58);
    dump("tap_down");
    report2(0x00);
    dump("tap_up");
    report2(0x61);
    report2(0x00);
    report2(0x5b);
    report2(0x00);
    dump("slides");
    report2(0x6e);
    report2(0x00);
    dump("squeeze_click");
    report2(0x6e);
    report2(0x61);
    report2(0x00);
    dump("squeeze_replaced");
    report2(0x6e);
    owner->squeeze_started -= UINT64_C(700000000);
    piano_pen_owner_tick(owner);
    dump("squeeze_hold");
    report2(0x5b);
    report2(0x00);
    dump("hold_replaced");
    report2(0x58);
    range(0);
    dump("tap_leaves_range");
    report2(0x00);
    report2(0x58);
    report2(0x00);
    dump("tap_out_of_range");
    owner->product = 0x4d80;
    range(1);
    dump("m80_enter");
    report2(0x4e);
    dump("m80_button1");
    report2(0);
    dump("m80_release1");
    report2(0x4b);
    dump("m80_button2");
    range(1);
    dump("m80_button2_frame");
    report2(0x58);
    report2(0x6e);
    report2(0);
    dump("m80_ignores_pro");
    range(0);
    dump("m80_leave");
    report2(0x4e);
    report2(0);
    dump("m80_out_of_range");
    return 0;
}
