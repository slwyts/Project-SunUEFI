// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Xiaomi Nanosic WN8030 keyboard authentication message framing and helpers.
 */
#ifndef XIAOMI_MIAUTH_H
#define XIAOMI_MIAUTH_H

#include <stddef.h>
#include <stdint.h>

#define MIAUTH_UID_BYTES 16
#define MIAUTH_KEYMETA_BYTES 4
#define MIAUTH_CHALLENGE_BYTES 16
#define MIAUTH_TOKEN_BYTES 16
#define MIAUTH_QSEE_BUF_BYTES 128

/* Returned by devauth when offline token computation succeeded while optional
 * persistent UID-list logging was skipped (no FS/RPMB write listener).
 */
#define MIAUTH_STATUS_OK 0x00000000U
#define MIAUTH_STATUS_TOKEN_OK_NO_PERSIST 0xaa00000dU

struct nanosic_auth_req_v1 {
	uint8_t uid[MIAUTH_UID_BYTES];
	uint8_t challenge[MIAUTH_CHALLENGE_BYTES];
};

struct nanosic_auth_req_v2 {
	uint8_t uid[MIAUTH_UID_BYTES];
	uint8_t challenge[MIAUTH_CHALLENGE_BYTES];
	uint8_t key_meta[MIAUTH_KEYMETA_BYTES];
};

void miauth_bytes_to_hex_upper(const uint8_t *src, size_t len, char *dst);

void miauth_choose_keymeta(const uint8_t km1[MIAUTH_KEYMETA_BYTES],
			   const uint8_t km2[MIAUTH_KEYMETA_BYTES],
			   uint8_t out[MIAUTH_KEYMETA_BYTES]);

void miauth_format_request(uint8_t out[MIAUTH_QSEE_BUF_BYTES],
			   const uint8_t uid[MIAUTH_UID_BYTES],
			   const uint8_t key_meta[MIAUTH_KEYMETA_BYTES],
			   const uint8_t challenge[MIAUTH_CHALLENGE_BYTES]);

/* Returns 0 when status indicates a valid offline token was produced, else -EREMOTEIO / -EMSGSIZE. */
int miauth_parse_response(const uint8_t in[MIAUTH_QSEE_BUF_BYTES], size_t len,
			  uint32_t *status_out, uint8_t token_out[MIAUTH_TOKEN_BYTES]);

/* Returns 'a', 'b', or 0 if androidboot.slot_suffix is absent/unknown. */
char miauth_slot_from_cmdline(const char *cmdline);

#endif
