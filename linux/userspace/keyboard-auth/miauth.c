// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Pure protocol framing helpers for Xiaomi Nanosic keyboard authentication.
 */
#include <errno.h>
#include <string.h>

#include "miauth.h"

static const uint8_t DEFAULT_KEYMETA[MIAUTH_KEYMETA_BYTES] = { 0x00, 0x00, 0x00, 0x02 };

void miauth_bytes_to_hex_upper(const uint8_t *src, size_t len, char *dst)
{
	static const char hex[] = "0123456789ABCDEF";

	for (size_t i = 0; i < len; i++) {
		dst[i * 2] = hex[(src[i] >> 4) & 0x0f];
		dst[i * 2 + 1] = hex[src[i] & 0x0f];
	}
}

static int is_all_zero(const uint8_t *buf, size_t len)
{
	for (size_t i = 0; i < len; i++) {
		if (buf[i] != 0)
			return 0;
	}
	return 1;
}

void miauth_choose_keymeta(const uint8_t km1[MIAUTH_KEYMETA_BYTES],
			   const uint8_t km2[MIAUTH_KEYMETA_BYTES],
			   uint8_t out[MIAUTH_KEYMETA_BYTES])
{
	const uint8_t *picked = (km1[0] & 0x40U) ? km2 : km1;

	if (is_all_zero(picked, MIAUTH_KEYMETA_BYTES))
		memcpy(out, DEFAULT_KEYMETA, MIAUTH_KEYMETA_BYTES);
	else
		memcpy(out, picked, MIAUTH_KEYMETA_BYTES);
}

void miauth_format_request(uint8_t out[MIAUTH_QSEE_BUF_BYTES],
			   const uint8_t uid[MIAUTH_UID_BYTES],
			   const uint8_t key_meta[MIAUTH_KEYMETA_BYTES],
			   const uint8_t challenge[MIAUTH_CHALLENGE_BYTES])
{
	uint32_t cmd = 1U;
	uint32_t subcmd = 0x2020U;
	const uint8_t *km = is_all_zero(key_meta, MIAUTH_KEYMETA_BYTES) ? DEFAULT_KEYMETA : key_meta;

	memset(out, 0, MIAUTH_QSEE_BUF_BYTES);
	memcpy(out + 0, &cmd, sizeof(cmd));
	memcpy(out + 4, &subcmd, sizeof(subcmd));
	miauth_bytes_to_hex_upper(uid, MIAUTH_UID_BYTES, (char *)(out + 12));
	miauth_bytes_to_hex_upper(km, MIAUTH_KEYMETA_BYTES, (char *)(out + 44));
	memcpy(out + 52, challenge, MIAUTH_CHALLENGE_BYTES);
}

int miauth_parse_response(const uint8_t in[MIAUTH_QSEE_BUF_BYTES], size_t len,
			  uint32_t *status_out, uint8_t token_out[MIAUTH_TOKEN_BYTES])
{
	uint32_t status = 0;

	if (len < 8 + MIAUTH_TOKEN_BYTES)
		return -EMSGSIZE;
	memcpy(&status, in, sizeof(status));
	if (status_out)
		*status_out = status;
	if (status != MIAUTH_STATUS_OK && status != MIAUTH_STATUS_TOKEN_OK_NO_PERSIST)
		return -EREMOTEIO;
	memcpy(token_out, in + 8, MIAUTH_TOKEN_BYTES);
	return 0;
}

char miauth_slot_from_cmdline(const char *cmdline)
{
	const char *p = cmdline;

	if (!p)
		return 0;
	while ((p = strstr(p, "androidboot.slot_suffix=")) != NULL) {
		if (p != cmdline && p[-1] != ' ' && p[-1] != '\t' && p[-1] != '\n') {
			p += 24;
			continue;
		}
		p += 24;
		if (p[0] == '_' && (p[1] == 'a' || p[1] == 'b') &&
		    (p[2] == '\0' || p[2] == ' ' || p[2] == '\t' || p[2] == '\n'))
			return p[1];
		if ((p[0] == 'a' || p[0] == 'b') &&
		    (p[1] == '\0' || p[1] == ' ' || p[1] == '\t' || p[1] == '\n'))
			return p[0];
	}
	return 0;
}
