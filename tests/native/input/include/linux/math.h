#pragma once
#include <linux/types.h>

/* Floor square root by shift-and-subtract. */
static inline u32 int_sqrt64(u64 x)
{
	u64 b, m, y = 0;

	if (x <= 1)
		return x;

	for (m = 1ULL; (m << 2) <= x && (m << 2) > m; m <<= 2)
		;
	while (m != 0) {
		b = y + m;
		y >>= 1;
		if (x >= b) {
			x -= b;
			y += m;
		}
		m >>= 2;
	}
	return y;
}
