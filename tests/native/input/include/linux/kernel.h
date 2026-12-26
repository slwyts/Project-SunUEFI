#pragma once
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define S32_MAX INT32_MAX
#define S16_MAX INT16_MAX
#define min(a,b) ((a) < (b) ? (a) : (b))
#define max(a,b) ((a) > (b) ? (a) : (b))
#define max_t(t,a,b) max((t)(a),(t)(b))
#define clamp(x,a,b) min(max((x),(a)),(b))
