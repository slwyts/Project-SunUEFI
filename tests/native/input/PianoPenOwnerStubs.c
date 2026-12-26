/* Replay never enables the pen. These functions only satisfy the linker. */
#include "piano-pen-owner.h"

struct piano_pen_owner *piano_pen_owner_create(const char *i, const char *h, uint64_t a)
{
    (void)i;
    (void)h;
    (void)a;
    return NULL;
}

void piano_pen_owner_destroy(struct piano_pen_owner *o)
{
    (void)o;
}

int piano_pen_owner_poll_fd(struct piano_pen_owner *o)
{
    (void)o;
    return -1;
}

void piano_pen_owner_read_hid(struct piano_pen_owner *o, short r)
{
    (void)o;
    (void)r;
}

void piano_pen_owner_tick(struct piano_pen_owner *o)
{
    (void)o;
}

int piano_pen_owner_record(struct piano_pen_owner *o, const uint8_t *f, size_t b, uint64_t t,
                           uint16_t s, struct piano_pen_output *out)
{
    (void)o;
    (void)f;
    (void)b;
    (void)t;
    (void)s;
    (void)out;
    return 0;
}

void piano_pen_owner_stats(const struct piano_pen_owner *o, struct piano_pen_owner_stats *s)
{
    (void)o;
    (void)s;
}

int piano_pen_owner_enable_input(struct piano_pen_owner *o)
{
    (void)o;
    return -1;
}
