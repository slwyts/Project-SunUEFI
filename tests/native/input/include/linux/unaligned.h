#pragma once
#include <linux/types.h>

static inline u16 get_unaligned_le16(const void *pointer)
{
    const u8 *p = pointer;
    return (u16)p[0] | (u16)p[1] << 8;
}

static inline u32 get_unaligned_le32(const void *pointer)
{
    const u8 *p = pointer;
    return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}
