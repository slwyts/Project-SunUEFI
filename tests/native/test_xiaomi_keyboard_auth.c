// SPDX-License-Identifier: BSD-3-Clause
/* Host unit tests for xiaomi-keyboard-auth: CBOR credentials, MiAuth framing,
 * slot cmdline parsing, MDT->ELF reconstruction, and read-only FAT16+VFAT LFN.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <assert.h>
#include <errno.h>
#include <linux/tee.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "../../linux/userspace/keyboard-auth/mdt_elf.h"
#include "../../linux/userspace/keyboard-auth/miauth.h"
#include "../../linux/userspace/keyboard-auth/qcomtee.h"

/* Guard fallback QTEE uAPI ABI values against Linux include/uapi/linux/tee.h. */
#ifndef TEE_GEN_CAP_OBJREF
#define TEST_TEE_GEN_CAP_OBJREF (1 << 4)
#else
#define TEST_TEE_GEN_CAP_OBJREF TEE_GEN_CAP_OBJREF
#endif
#ifndef TEE_OBJREF_NULL
#define TEST_TEE_OBJREF_NULL ((__u64)(-1))
#else
#define TEST_TEE_OBJREF_NULL TEE_OBJREF_NULL
#endif
_Static_assert(TEST_TEE_GEN_CAP_OBJREF == 0x10U, "TEE_GEN_CAP_OBJREF must be (1 << 4)");
_Static_assert(TEST_TEE_OBJREF_NULL == (uint64_t)-1, "TEE_OBJREF_NULL must be (u64)-1");
#ifdef TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INPUT
_Static_assert(TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INPUT == 11, "OBJREF_INPUT must be 11");
_Static_assert(TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_OUTPUT == 12, "OBJREF_OUTPUT must be 12");
#endif
#ifdef TEE_IOC_OBJECT_INVOKE
_Static_assert(offsetof(struct tee_ioctl_object_invoke_arg, id) == 0, "invoke_arg.id offset");
_Static_assert(offsetof(struct tee_ioctl_object_invoke_arg, op) == 8, "invoke_arg.op offset");
_Static_assert(offsetof(struct tee_ioctl_object_invoke_arg, ret) == 12, "invoke_arg.ret offset");
_Static_assert(offsetof(struct tee_ioctl_object_invoke_arg, num_params) == 16, "invoke_arg.num_params offset");
_Static_assert(sizeof(struct tee_ioctl_object_invoke_arg) == 24, "invoke_arg size");
#endif

static void put_le16(uint8_t *p, uint16_t v)
{
	p[0] = (uint8_t)(v & 0xff);
	p[1] = (uint8_t)(v >> 8);
}

static void put_le32(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)(v & 0xff);
	p[1] = (uint8_t)((v >> 8) & 0xff);
	p[2] = (uint8_t)((v >> 16) & 0xff);
	p[3] = (uint8_t)((v >> 24) & 0xff);
}

static void put_le64(uint8_t *p, uint64_t v)
{
	put_le32(p, (uint32_t)(v & 0xffffffffU));
	put_le32(p + 4, (uint32_t)(v >> 32));
}

static void test_cbor_credentials(void)
{
	uint8_t buf[64];
	/* uid=0, time_ms=0x019b5a001122 (6-byte uint -> 0x1b + 8 big-endian bytes) */
	size_t n = qtee_encode_credentials_cbor(buf, sizeof(buf), 0, 0x019b5a001122LL);
	const uint8_t expected1[] = {
		0xa2, 0x01, 0x00, 0x06, 0x1b,
		0x00, 0x00, 0x01, 0x9b, 0x5a, 0x00, 0x11, 0x22,
	};
	assert(n == sizeof(expected1));
	assert(memcmp(buf, expected1, n) == 0);

	/* uid=1000 (0x03e8 -> 0x19 0x03 0xe8), time_ms=100 (0x18 0x64) */
	n = qtee_encode_credentials_cbor(buf, sizeof(buf), 1000, 100);
	const uint8_t expected2[] = {
		0xa2, 0x01, 0x19, 0x03, 0xe8, 0x06, 0x18, 0x64,
	};
	assert(n == sizeof(expected2));
	assert(memcmp(buf, expected2, n) == 0);

	/* Small buffer must fail safely */
	assert(qtee_encode_credentials_cbor(buf, 3, 0, 0) == 0);
}

static void test_miauth_framing_and_slot(void)
{
	uint8_t km[4];
	const uint8_t km1_valid[4] = { 0x00, 0x00, 0x00, 0x02 };
	const uint8_t km2_alt[4] = { 0x00, 0x00, 0x00, 0x05 };
	const uint8_t km1_bit6[4] = { 0x40, 0x00, 0x00, 0x02 };
	const uint8_t km_zero[4] = { 0, 0, 0, 0 };

	miauth_choose_keymeta(km1_valid, km2_alt, km);
	assert(memcmp(km, km1_valid, 4) == 0);
	miauth_choose_keymeta(km1_bit6, km2_alt, km);
	assert(memcmp(km, km2_alt, 4) == 0);
	miauth_choose_keymeta(km_zero, km2_alt, km);
	assert(memcmp(km, km1_valid, 4) == 0); /* fallback to 00000002 */

	const uint8_t uid[16] = {
		0x01, 0x23, 0x45, 0x67, 0x89, 0xab, 0xcd, 0xef,
		0x10, 0x32, 0x54, 0x76, 0x98, 0xba, 0xdc, 0xfe,
	};
	const uint8_t chal[16] = {
		0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff, 0x11, 0x22,
		0x33, 0x44, 0x55, 0x66, 0x77, 0x88, 0x99, 0x00,
	};
	uint8_t req[128];
	miauth_format_request(req, uid, km2_alt, chal);
	uint32_t cmd = 0, subcmd = 0;
	memcpy(&cmd, req, 4);
	memcpy(&subcmd, req + 4, 4);
	assert(cmd == 1U && subcmd == 0x2020U);
	assert(memcmp(req + 12, "0123456789ABCDEF1032547698BADCFE", 32) == 0);
	assert(memcmp(req + 44, "00000005", 8) == 0);
	assert(memcmp(req + 52, chal, 16) == 0);

	/* Zero key_meta falls back to 00000002 */
	miauth_format_request(req, uid, km_zero, chal);
	assert(memcmp(req + 44, "00000002", 8) == 0);

	/* Response parsing */
	uint8_t rsp[128] = { 0 };
	uint8_t tok[16] = { 0 };
	uint32_t st = 0;
	put_le32(rsp, MIAUTH_STATUS_TOKEN_OK_NO_PERSIST);
	memset(rsp + 8, 0x5a, 16);
	assert(miauth_parse_response(rsp, sizeof(rsp), &st, tok) == 0);
	assert(st == MIAUTH_STATUS_TOKEN_OK_NO_PERSIST);
	assert(tok[0] == 0x5a && tok[15] == 0x5a);

	put_le32(rsp, MIAUTH_STATUS_OK);
	assert(miauth_parse_response(rsp, sizeof(rsp), &st, tok) == 0);
	assert(st == 0);

	put_le32(rsp, 0xdeadbeefU);
	assert(miauth_parse_response(rsp, sizeof(rsp), &st, tok) == -EREMOTEIO);
	assert(miauth_parse_response(rsp, 10, &st, tok) == -EMSGSIZE);

	/* Cmdline slot parsing */
	assert(miauth_slot_from_cmdline("console=tty0 androidboot.slot_suffix=_b quiet") == 'b');
	assert(miauth_slot_from_cmdline("androidboot.slot_suffix=_a") == 'a');
	assert(miauth_slot_from_cmdline("foo_androidboot.slot_suffix=_b") == 0);
	assert(miauth_slot_from_cmdline("console=tty0") == 0);
}

static uint8_t lfn_checksum(const uint8_t s[11])
{
	uint8_t sum = 0;
	for (int i = 0; i < 11; i++)
		sum = (uint8_t)(((sum & 1U) << 7) + (sum >> 1) + s[i]);
	return sum;
}

static void write_lfn_entry(uint8_t *e, const char *name, const uint8_t short83[11])
{
	static const uint8_t off[13] = { 1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30 };
	memset(e, 0xff, 32);
	e[0] = 0x41; /* seq 1 | last */
	e[11] = 0x0f;
	e[12] = 0x00;
	e[13] = lfn_checksum(short83);
	e[26] = 0;
	e[27] = 0;
	size_t len = strlen(name);
	for (size_t i = 0; i < 13; i++) {
		uint16_t ch = (i < len) ? (uint8_t)name[i] : (i == len ? 0x0000 : 0xffff);
		put_le16(e + off[i], ch);
	}
}

static void write_short_entry(uint8_t *e, const uint8_t short83[11], uint8_t attr,
			      uint16_t clus, uint32_t size)
{
	memset(e, 0, 32);
	memcpy(e, short83, 11);
	e[11] = attr;
	put_le16(e + 26, clus);
	put_le32(e + 28, size);
}

static void test_mdt_and_fat16_vfat_lfn(void)
{
	/* Build a minimal valid ELF64 .mdt + .b00 + .b01 */
	uint8_t mdt[64 + 2 * 56];
	memset(mdt, 0, sizeof(mdt));
	memcpy(mdt, "\177ELF", 4);
	mdt[4] = 2; /* ELF64 */
	mdt[5] = 1; /* little-endian */
	put_le64(mdt + 32, 64); /* e_phoff */
	put_le16(mdt + 54, 56); /* e_phentsize */
	put_le16(mdt + 56, 2);  /* e_phnum */

	/* ph[0]: offset 0, filesz sizeof(mdt) */
	put_le64(mdt + 64 + 8, 0);
	put_le64(mdt + 64 + 32, sizeof(mdt));
	/* ph[1]: offset 0x200, filesz 16 */
	put_le64(mdt + 64 + 56 + 8, 0x200);
	put_le64(mdt + 64 + 56 + 32, 16);

	uint8_t seg1[16];
	for (int i = 0; i < 16; i++)
		seg1[i] = (uint8_t)(0xa0 + i);

	/* Synthesize a 4KiB-sector FAT16 image with hashed short name + VFAT LFN "image"
	 * mirroring the real Xiaomi Pad 8 Pro modem_a partition layout.
	 */
	const uint32_t bps = 4096;
	const uint32_t spc = 1;
	const uint32_t rsvd = 1;
	const uint32_t nfats = 2;
	const uint32_t fat_sec = 4;
	const uint32_t root_ent = 128; /* 4096 bytes = 1 sector */
	const uint32_t root_sec = (root_ent * 32) / bps;
	const uint32_t first_data = rsvd + nfats * fat_sec + root_sec;
	const uint32_t total_sec = first_data + 4200; /* >= 4085 clusters -> FAT16 */
	const size_t img_size = (size_t)total_sec * bps;

	uint8_t *img = calloc(1, img_size);
	assert(img != NULL);

	/* BPB */
	put_le16(img + 11, (uint16_t)bps);
	img[13] = (uint8_t)spc;
	put_le16(img + 14, (uint16_t)rsvd);
	img[16] = (uint8_t)nfats;
	put_le16(img + 17, (uint16_t)root_ent);
	put_le16(img + 19, (uint16_t)total_sec);
	put_le16(img + 22, (uint16_t)fat_sec);
	img[510] = 0x55;
	img[511] = 0xaa;

	/* FAT table: mark clusters 2..5 as EOF (0xffff) */
	uint8_t *fat = img + rsvd * bps;
	put_le16(fat + 2 * 2, 0xffff);
	put_le16(fat + 3 * 2, 0xffff);
	put_le16(fat + 4 * 2, 0xffff);
	put_le16(fat + 5 * 2, 0xffff);

	/* Root directory: LFN "image" with hashed 8.3 "PCAFUI~2   " -> cluster 2 */
	uint8_t *root_dir = img + (rsvd + nfats * fat_sec) * bps;
	const uint8_t img_short[12] = "PCAFUI~2   ";
	write_lfn_entry(root_dir + 0, "image", img_short);
	write_short_entry(root_dir + 32, img_short, 0x10, 2, 0);

	/* Cluster 2: "image" directory containing devauth.mdt (clus 3), .b00 (clus 4), .b01 (clus 5) */
	uint8_t *img_dir = img + (size_t)first_data * bps;
	const uint8_t mdt83[12] = "DEVAUTH MDT";
	const uint8_t b0083[12] = "DEVAUTH B00";
	const uint8_t b0183[12] = "DEVAUTH B01";
	write_short_entry(img_dir + 0, mdt83, 0x20, 3, (uint32_t)sizeof(mdt));
	write_short_entry(img_dir + 32, b0083, 0x20, 4, (uint32_t)sizeof(mdt));
	write_short_entry(img_dir + 64, b0183, 0x20, 5, (uint32_t)sizeof(seg1));

	/* File data in clusters 3, 4, 5 */
	memcpy(img + (size_t)(first_data + 1) * bps, mdt, sizeof(mdt));
	memcpy(img + (size_t)(first_data + 2) * bps, mdt, sizeof(mdt));
	memcpy(img + (size_t)(first_data + 3) * bps, seg1, sizeof(seg1));

	char path[] = "/tmp/test-modem-fat-XXXXXX";
	int fd = mkstemp(path);
	assert(fd >= 0);
	size_t written = 0;
	while (written < img_size) {
		ssize_t n = write(fd, img + written, img_size - written);
		assert(n > 0);
		written += (size_t)n;
	}
	close(fd);
	free(img);

	uint8_t *elf = NULL;
	size_t elf_len = 0;
	int ret = mdt_reconstruct_from_fat(path, "image", "devauth", &elf, &elf_len);
	unlink(path);
	assert(ret == 0);
	assert(elf_len == 0x200 + 16);
	assert(memcmp(elf, mdt, sizeof(mdt)) == 0);
	assert(memcmp(elf + 0x200, seg1, sizeof(seg1)) == 0);
	free(elf);
}

int main(void)
{
	test_cbor_credentials();
	test_miauth_framing_and_slot();
	test_mdt_and_fat16_vfat_lfn();
	puts("xiaomi-keyboard-auth host tests: CBOR/framing/slot/MDT-ELF/FAT16-LFN PASS");
	return 0;
}
