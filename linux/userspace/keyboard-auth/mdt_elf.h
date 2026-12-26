// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Read-only Qualcomm MDT + .bNN ELF reconstructor and FAT16/FAT32 partition reader.
 * Never writes to Android partitions or requires mount(2).
 */
#ifndef XIAOMI_MDT_ELF_H
#define XIAOMI_MDT_ELF_H

#include <stddef.h>
#include <stdint.h>

#define MIAUTH_TA_MAX_BYTES (8U * 1024U * 1024U)

struct mdt_segment_reader {
	void *ctx;
	/* Read a named file (e.g. "devauth.mdt" or "devauth.b01") into malloc'd buffer. */
	int (*read_file)(void *ctx, const char *filename, uint8_t **data_out, size_t *len_out);
};

/* Reconstruct a unified ELF image from <stem>.mdt and <stem>.b00..bNN. */
int mdt_reconstruct_elf(const struct mdt_segment_reader *reader, const char *stem,
			uint8_t **elf_out, size_t *len_out);

/* Read a pre-assembled TA file directly from filesystem. */
int mdt_read_regular_file(const char *path, uint8_t **data_out, size_t *len_out);

/* Reconstruct <stem> from a read-only directory containing .mdt and .bNN files. */
int mdt_reconstruct_from_dir(const char *dir_path, const char *stem,
			     uint8_t **elf_out, size_t *len_out);

/* Reconstruct /image/<stem> from a read-only FAT16/FAT32 image or block device (O_RDONLY). */
int mdt_reconstruct_from_fat(const char *device_path, const char *subdir, const char *stem,
			     uint8_t **elf_out, size_t *len_out);

#endif
