#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>

typedef uint32_t u32;
struct seq_file { char text[256]; };
struct device_node { const char *model; };
static struct device_node node;
static bool present;
static unsigned int released;

#define MIDR_REVISION(value) ((value) & 15)
#define COMPAT_ELF_PLATFORM "v8l"

static struct device_node *of_get_cpu_node(int cpu, void *unused)
{
    (void)unused;
    if (cpu != 3)
        exit(3);
    return present ? &node : NULL;
}

static int of_property_read_string(struct device_node *cpu, const char *key,
                                   const char **value)
{
    if (strcmp(key, "model") || !cpu->model)
        return -1;
    *value = cpu->model;
    return 0;
}

static void of_node_put(struct device_node *cpu)
{
    if (cpu)
        released++;
}

static void seq_printf(struct seq_file *m, const char *format, ...)
{
    va_list args;
    va_start(args, format);
    vsnprintf(m->text, sizeof(m->text), format, args);
    va_end(args);
}

#include "cpuinfo-model.inc"

int main(int argc, char **argv)
{
    struct seq_file m = { 0 };
    if (argc != 3)
        return 2;
    present = strcmp(argv[1], "no-node") != 0;
    node.model = present && strcmp(argv[1], "no-model") ? argv[1] : NULL;
    cpuinfo_show_model(&m, 3, 7, atoi(argv[2]) != 0);
    fputs(m.text, stdout);
    return released != (present ? 1U : 0U);
}
