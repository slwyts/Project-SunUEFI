// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Read-only Qualcomm split-ELF (.mdt + .bNN) reconstructor and minimal
 * read-only FAT16/FAT32 8.3 reader for Android modem partitions.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "mdt_elf.h"

static uint16_t le16(const uint8_t *p)
{
	return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t le32(const uint8_t *p)
{
	return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
	       ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t le64(const uint8_t *p)
{
	return (uint64_t)le32(p) | ((uint64_t)le32(p + 4) << 32);
}

static int pread_exact(int fd, void *buf, size_t len, uint64_t offset)
{
	uint8_t *dst = buf;
	size_t done = 0;

	if (offset > (uint64_t)INT64_MAX)
		return -EINVAL;
	while (done < len) {
		ssize_t n = pread(fd, dst + done, len - done, (off_t)(offset + done));

		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			return n < 0 ? -errno : -EIO;
		done += (size_t)n;
	}
	return 0;
}

int mdt_read_regular_file(const char *path, uint8_t **data_out, size_t *len_out)
{
	struct stat st;
	int fd;
	uint8_t *buf = NULL;
	int ret = 0;

	*data_out = NULL;
	*len_out = 0;
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -errno;
	if (fstat(fd, &st) < 0) {
		ret = -errno;
		goto out;
	}
	if (!S_ISREG(st.st_mode) || st.st_size < 0 ||
	    (uint64_t)st.st_size > MIAUTH_TA_MAX_BYTES) {
		ret = -EINVAL;
		goto out;
	}
	buf = malloc(st.st_size ? (size_t)st.st_size : 1);
	if (!buf) {
		ret = -ENOMEM;
		goto out;
	}
	for (size_t off = 0; off < (size_t)st.st_size;) {
		ssize_t n = read(fd, buf + off, (size_t)st.st_size - off);

		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0) {
			ret = n < 0 ? -errno : -EIO;
			goto out;
		}
		off += (size_t)n;
	}
	*data_out = buf;
	*len_out = (size_t)st.st_size;
	buf = NULL;
out:
	free(buf);
	close(fd);
	return ret;
}

int mdt_reconstruct_elf(const struct mdt_segment_reader *reader, const char *stem,
			uint8_t **elf_out, size_t *len_out)
{
	char name[128];
	uint8_t *mdt = NULL;
	size_t mdt_len = 0;
	uint8_t *image = NULL;
	size_t total_len = 0;
	int ret;

	*elf_out = NULL;
	*len_out = 0;
	if (!reader || !reader->read_file || !stem || !*stem)
		return -EINVAL;

	if (snprintf(name, sizeof(name), "%s.mdt", stem) >= (int)sizeof(name))
		return -ENAMETOOLONG;
	ret = reader->read_file(reader->ctx, name, &mdt, &mdt_len);
	if (ret)
		return ret;

	if (mdt_len < 52 || memcmp(mdt, "\177ELF", 4) != 0 || mdt[5] != 1) {
		ret = -EINVAL;
		goto out;
	}
	uint8_t elf_class = mdt[4];
	uint64_t phoff;
	uint16_t phentsize, phnum;

	if (elf_class == 1) {
		phoff = le32(mdt + 28);
		phentsize = le16(mdt + 42);
		phnum = le16(mdt + 44);
		if (phentsize < 32) {
			ret = -EINVAL;
			goto out;
		}
	} else if (elf_class == 2) {
		if (mdt_len < 64) {
			ret = -EINVAL;
			goto out;
		}
		phoff = le64(mdt + 32);
		phentsize = le16(mdt + 54);
		phnum = le16(mdt + 56);
		if (phentsize < 56) {
			ret = -EINVAL;
			goto out;
		}
	} else {
		ret = -EINVAL;
		goto out;
	}

	if (phnum == 0 || phnum > 100 ||
	    phoff > mdt_len || (uint64_t)phentsize * phnum > mdt_len - phoff) {
		ret = -EINVAL;
		goto out;
	}

	total_len = mdt_len;
	for (uint16_t i = 0; i < phnum; i++) {
		const uint8_t *ph = mdt + phoff + (size_t)i * phentsize;
		uint64_t p_offset = (elf_class == 1) ? le32(ph + 4) : le64(ph + 8);
		uint64_t p_filesz = (elf_class == 1) ? le32(ph + 16) : le64(ph + 32);

		if (p_filesz > MIAUTH_TA_MAX_BYTES ||
		    p_offset > MIAUTH_TA_MAX_BYTES - p_filesz) {
			ret = -EFBIG;
			goto out;
		}
		if (p_offset + p_filesz > total_len)
			total_len = (size_t)(p_offset + p_filesz);
	}

	image = calloc(1, total_len);
	if (!image) {
		ret = -ENOMEM;
		goto out;
	}
	memcpy(image, mdt, mdt_len);

	for (uint16_t i = 0; i < phnum; i++) {
		const uint8_t *ph = mdt + phoff + (size_t)i * phentsize;
		uint64_t p_offset = (elf_class == 1) ? le32(ph + 4) : le64(ph + 8);
		uint64_t p_filesz = (elf_class == 1) ? le32(ph + 16) : le64(ph + 32);
		uint8_t *seg = NULL;
		size_t seg_len = 0;

		if (p_filesz == 0)
			continue;
		if (snprintf(name, sizeof(name), "%s.b%02u", stem, (unsigned int)i) >=
		    (int)sizeof(name)) {
			ret = -ENAMETOOLONG;
			goto out;
		}
		ret = reader->read_file(reader->ctx, name, &seg, &seg_len);
		if (ret)
			goto out;
		if (seg_len != p_filesz) {
			free(seg);
			ret = -EBADMSG;
			goto out;
		}
		memcpy(image + p_offset, seg, seg_len);
		free(seg);
	}

	*elf_out = image;
	*len_out = total_len;
	image = NULL;
	ret = 0;

out:
	free(image);
	free(mdt);
	return ret;
}

static int dir_read_file(void *ctx, const char *filename, uint8_t **data_out, size_t *len_out)
{
	char path[PATH_MAX];
	int n = snprintf(path, sizeof(path), "%s/%s", (const char *)ctx, filename);

	if (n < 0 || (size_t)n >= sizeof(path))
		return -ENAMETOOLONG;
	return mdt_read_regular_file(path, data_out, len_out);
}

int mdt_reconstruct_from_dir(const char *dir_path, const char *stem,
			     uint8_t **elf_out, size_t *len_out)
{
	struct mdt_segment_reader reader = {
		.ctx = (void *)dir_path,
		.read_file = dir_read_file,
	};
	return mdt_reconstruct_elf(&reader, stem, elf_out, len_out);
}

/* ---------------- Read-only FAT16 / FAT32 8.3 reader ---------------- */

struct fat_fs {
	int fd;
	uint32_t bytes_per_sector;
	uint32_t sectors_per_cluster;
	uint32_t cluster_bytes;
	uint32_t fat_offset;
	uint32_t root_dir_offset;
	uint32_t root_dir_bytes;
	uint32_t data_offset;
	uint32_t root_cluster;
	uint32_t total_clusters;
	int is_fat32;
	uint32_t target_dir_cluster;
	int target_is_root;
};

static int fat_format_83(const char *name, char out[11])
{
	memset(out, ' ', 11);
	const char *dot = strchr(name, '.');
	size_t base_len = dot ? (size_t)(dot - name) : strlen(name);
	size_t ext_len = dot ? strlen(dot + 1) : 0;

	if (base_len == 0 || base_len > 8 || ext_len > 3)
		return -EINVAL;
	for (size_t i = 0; i < base_len; i++) {
		unsigned char c = (unsigned char)name[i];
		if (c <= 0x20 || c == '/' || c == '\\')
			return -EINVAL;
		out[i] = (char)toupper(c);
	}
	for (size_t i = 0; i < ext_len; i++) {
		unsigned char c = (unsigned char)dot[1 + i];
		if (c <= 0x20 || c == '/' || c == '\\' || c == '.')
			return -EINVAL;
		out[8 + i] = (char)toupper(c);
	}
	return 0;
}

static int fat_next_cluster(const struct fat_fs *fs, uint32_t cluster, uint32_t *next_out)
{
	uint8_t entry[4];
	int ret;

	if (cluster < 2 || cluster >= fs->total_clusters + 2)
		return -EIO;
	if (fs->is_fat32) {
		ret = pread_exact(fs->fd, entry, 4,
				  (uint64_t)fs->fat_offset + (uint64_t)cluster * 4);
		if (ret)
			return ret;
		uint32_t val = le32(entry) & 0x0fffffffU;
		*next_out = (val >= 0x0ffffff8U) ? 0 : val;
	} else {
		ret = pread_exact(fs->fd, entry, 2,
				  (uint64_t)fs->fat_offset + (uint64_t)cluster * 2);
		if (ret)
			return ret;
		uint32_t val = le16(entry);
		*next_out = (val >= 0xfff8U) ? 0 : val;
	}
	return 0;
}

static uint64_t fat_cluster_offset(const struct fat_fs *fs, uint32_t cluster)
{
	return (uint64_t)fs->data_offset + (uint64_t)(cluster - 2) * fs->cluster_bytes;
}

static uint8_t fat_lfn_checksum(const uint8_t short_name[11])
{
	uint8_t sum = 0;

	for (int i = 0; i < 11; i++)
		sum = (uint8_t)(((sum & 1U) << 7) + (sum >> 1) + short_name[i]);
	return sum;
}

struct fat_lfn_state {
	char name[260];
	uint8_t checksum;
	uint8_t expected_seq;
	int valid;
};

static void fat_lfn_reset(struct fat_lfn_state *lfn)
{
	memset(lfn, 0, sizeof(*lfn));
}

static void fat_lfn_collect(struct fat_lfn_state *lfn, const uint8_t e[32])
{
	static const uint8_t offsets[13] = {
		1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30
	};
	uint8_t seq = e[0] & 0x1fU;
	int is_last = (e[0] & 0x40U) != 0;

	if (seq == 0 || seq > 20) {
		fat_lfn_reset(lfn);
		return;
	}
	if (is_last) {
		fat_lfn_reset(lfn);
		lfn->checksum = e[13];
		lfn->expected_seq = seq;
		lfn->valid = 1;
	} else if (!lfn->valid || seq != lfn->expected_seq || e[13] != lfn->checksum) {
		fat_lfn_reset(lfn);
		return;
	}

	size_t base = (size_t)(seq - 1) * 13;
	for (size_t i = 0; i < 13 && base + i < sizeof(lfn->name) - 1; i++) {
		uint16_t ch = le16(e + offsets[i]);

		if (ch == 0x0000 || ch == 0xffff)
			lfn->name[base + i] = '\0';
		else if (ch < 0x80)
			lfn->name[base + i] = (char)ch;
		else
			lfn->name[base + i] = '?';
	}
	lfn->expected_seq = (uint8_t)(seq - 1);
}

static int ascii_strcasecmp(const char *a, const char *b)
{
	while (*a && *b) {
		int ca = tolower((unsigned char)*a++);
		int cb = tolower((unsigned char)*b++);

		if (ca != cb)
			return ca - cb;
	}
	return tolower((unsigned char)*a) - tolower((unsigned char)*b);
}

static int fat_scan_entries(const struct fat_fs *fs, const uint8_t *buf, size_t len,
			    const char *target_name, const char target83[11], int have83,
			    int want_dir, struct fat_lfn_state *lfn,
			    uint32_t *cluster_out, uint32_t *size_out)
{
	for (size_t off = 0; off + 32 <= len; off += 32) {
		const uint8_t *e = buf + off;

		if (e[0] == 0x00)
			return -ENOENT; /* End of directory. */
		if (e[0] == 0xe5) {
			fat_lfn_reset(lfn);
			continue; /* Deleted entry. */
		}
		uint8_t attr = e[11];
		if (attr == 0x0f) {
			fat_lfn_collect(lfn, e);
			continue;
		}
		if (attr & 0x08) {
			fat_lfn_reset(lfn);
			continue; /* Volume label. */
		}

		int lfn_match = (lfn->valid && lfn->expected_seq == 0 &&
				 fat_lfn_checksum(e) == lfn->checksum &&
				 ascii_strcasecmp(lfn->name, target_name) == 0);
		int short_match = (have83 && memcmp(e, target83, 11) == 0);
		fat_lfn_reset(lfn);

		int is_dir = (attr & 0x10) != 0;
		if (is_dir != want_dir)
			continue;
		if (lfn_match || short_match) {
			uint32_t hi = fs->is_fat32 ? le16(e + 20) : 0;
			uint32_t lo = le16(e + 26);
			*cluster_out = (hi << 16) | lo;
			*size_out = le32(e + 28);
			return 0;
		}
	}
	return 1; /* Keep scanning next cluster. */
}

static int fat_find_in_dir(const struct fat_fs *fs, uint32_t dir_cluster, int is_root_fat16,
			   const char *name, int want_dir,
			   uint32_t *cluster_out, uint32_t *size_out)
{
	char target83[11];
	int have83 = (fat_format_83(name, target83) == 0);
	struct fat_lfn_state lfn;
	int ret;

	fat_lfn_reset(&lfn);
	if (is_root_fat16) {
		uint8_t *buf = malloc(fs->root_dir_bytes);
		if (!buf)
			return -ENOMEM;
		ret = pread_exact(fs->fd, buf, fs->root_dir_bytes, fs->root_dir_offset);
		if (!ret) {
			ret = fat_scan_entries(fs, buf, fs->root_dir_bytes, name,
					       target83, have83, want_dir, &lfn,
					       cluster_out, size_out);
			if (ret > 0)
				ret = -ENOENT;
		}
		free(buf);
		return ret;
	}

	uint8_t *buf = malloc(fs->cluster_bytes);
	if (!buf)
		return -ENOMEM;
	uint32_t cur = dir_cluster;
	ret = -ENOENT;
	for (unsigned int hops = 0; cur >= 2 && hops < 4096; hops++) {
		ret = pread_exact(fs->fd, buf, fs->cluster_bytes, fat_cluster_offset(fs, cur));
		if (ret)
			break;
		ret = fat_scan_entries(fs, buf, fs->cluster_bytes, name,
				       target83, have83, want_dir, &lfn,
				       cluster_out, size_out);
		if (ret <= 0)
			break;
		uint32_t next = 0;
		ret = fat_next_cluster(fs, cur, &next);
		if (ret)
			break;
		if (!next) {
			ret = -ENOENT;
			break;
		}
		cur = next;
	}
	free(buf);
	return ret > 0 ? -ENOENT : ret;
}

static int fat_read_chain(const struct fat_fs *fs, uint32_t start_cluster, uint32_t file_size,
			  uint8_t **data_out, size_t *len_out)
{
	if (file_size > MIAUTH_TA_MAX_BYTES)
		return -EFBIG;
	uint8_t *out = malloc(file_size ? file_size : 1);
	if (!out)
		return -ENOMEM;

	size_t copied = 0;
	uint32_t cur = start_cluster;
	uint32_t max_hops = (file_size + fs->cluster_bytes - 1) / fs->cluster_bytes + 1;

	for (uint32_t hop = 0; copied < file_size && hop < max_hops; hop++) {
		if (cur < 2 || cur >= fs->total_clusters + 2) {
			free(out);
			return -EIO;
		}
		size_t chunk = file_size - copied;
		if (chunk > fs->cluster_bytes)
			chunk = fs->cluster_bytes;
		int ret = pread_exact(fs->fd, out + copied, chunk, fat_cluster_offset(fs, cur));
		if (ret) {
			free(out);
			return ret;
		}
		copied += chunk;
		if (copied < file_size) {
			uint32_t next = 0;
			ret = fat_next_cluster(fs, cur, &next);
			if (ret || !next) {
				free(out);
				return ret ? ret : -EIO;
			}
			cur = next;
		}
	}
	if (copied != file_size) {
		free(out);
		return -EIO;
	}
	*data_out = out;
	*len_out = file_size;
	return 0;
}

static int fat_open_fs(int fd, struct fat_fs *fs)
{
	uint8_t bpb[512];
	int ret = pread_exact(fd, bpb, sizeof(bpb), 0);

	if (ret)
		return ret;
	if (bpb[510] != 0x55 || bpb[511] != 0xaa)
		return -EINVAL;

	memset(fs, 0, sizeof(*fs));
	fs->fd = fd;
	fs->bytes_per_sector = le16(bpb + 11);
	fs->sectors_per_cluster = bpb[13];
	uint32_t reserved_sectors = le16(bpb + 14);
	uint32_t num_fats = bpb[16];
	uint32_t root_entries = le16(bpb + 17);
	uint32_t total_sectors = le16(bpb + 19);
	if (total_sectors == 0)
		total_sectors = le32(bpb + 32);
	uint32_t fat_sectors = le16(bpb + 22);
	if (fat_sectors == 0)
		fat_sectors = le32(bpb + 36);

	if (fs->bytes_per_sector < 512 || fs->bytes_per_sector > 4096 ||
	    (fs->bytes_per_sector & (fs->bytes_per_sector - 1)) != 0 ||
	    fs->sectors_per_cluster == 0 ||
	    (fs->sectors_per_cluster & (fs->sectors_per_cluster - 1)) != 0 ||
	    num_fats == 0 || fat_sectors == 0)
		return -EINVAL;

	fs->cluster_bytes = fs->bytes_per_sector * fs->sectors_per_cluster;
	if (fs->cluster_bytes > 256U * 1024U)
		return -EINVAL;

	uint32_t root_dir_sectors =
		((root_entries * 32U) + (fs->bytes_per_sector - 1)) / fs->bytes_per_sector;
	uint32_t first_data_sector = reserved_sectors + num_fats * fat_sectors + root_dir_sectors;
	if (total_sectors <= first_data_sector)
		return -EINVAL;

	fs->total_clusters = (total_sectors - first_data_sector) / fs->sectors_per_cluster;
	fs->is_fat32 = (root_entries == 0 && fs->total_clusters >= 65525U) ||
		       (le16(bpb + 22) == 0);
	if (!fs->is_fat32 && fs->total_clusters < 4085U)
		return -ENOTSUP; /* FAT12 not supported. */

	fs->fat_offset = reserved_sectors * fs->bytes_per_sector;
	fs->root_dir_offset = (reserved_sectors + num_fats * fat_sectors) * fs->bytes_per_sector;
	fs->root_dir_bytes = root_dir_sectors * fs->bytes_per_sector;
	fs->data_offset = first_data_sector * fs->bytes_per_sector;
	fs->root_cluster = fs->is_fat32 ? le32(bpb + 44) : 0;
	fs->target_dir_cluster = fs->root_cluster;
	fs->target_is_root = !fs->is_fat32;
	return 0;
}

static int fat_reader_cb(void *ctx, const char *filename, uint8_t **data_out, size_t *len_out)
{
	const struct fat_fs *fs = ctx;
	uint32_t cluster = 0, size = 0;
	int ret = fat_find_in_dir(fs, fs->target_dir_cluster, fs->target_is_root,
				  filename, 0, &cluster, &size);
	if (ret)
		return ret;
	return fat_read_chain(fs, cluster, size, data_out, len_out);
}

int mdt_reconstruct_from_fat(const char *device_path, const char *subdir, const char *stem,
			     uint8_t **elf_out, size_t *len_out)
{
	struct fat_fs fs;
	int fd = open(device_path, O_RDONLY | O_CLOEXEC);
	int ret;

	*elf_out = NULL;
	*len_out = 0;
	if (fd < 0)
		return -errno;

	ret = fat_open_fs(fd, &fs);
	if (ret)
		goto out;

	if (subdir && *subdir) {
		uint32_t dir_cluster = 0, dir_size = 0;

		ret = fat_find_in_dir(&fs, fs.root_cluster, !fs.is_fat32,
				      subdir, 1, &dir_cluster, &dir_size);
		if (ret)
			goto out;
		fs.target_dir_cluster = dir_cluster;
		fs.target_is_root = 0;
	}

	struct mdt_segment_reader reader = {
		.ctx = &fs,
		.read_file = fat_reader_cb,
	};
	ret = mdt_reconstruct_elf(&reader, stem, elf_out, len_out);

out:
	close(fd);
	return ret;
}
