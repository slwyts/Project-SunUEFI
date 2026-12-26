// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Generic Xiaomi Nanosic keyboard authentication daemon over Linux /dev/tee0.
 * Zero prebuilt static libraries; loads the device's signed devauth TA either
 * from /usr/lib/firmware/xiaomi/devauth.mbn or read-only from the active
 * Android modem partition (image/devauth.mdt + .bNN) without writing storage.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "mdt_elf.h"
#include "miauth.h"
#include "qcomtee.h"

#define QSEECOM_APPLOADER_UID 122U
#define DEVAUTH_APP_NAME "devauth"

static volatile sig_atomic_t stop_requested;

static void handle_signal(int sig)
{
	(void)sig;
	stop_requested = 1;
}

struct devauth_session {
	QteeObject root;
	QteeObject env;
	QteeObject loader;
	QteeObject app;
	uint32_t architecture;
	int loaded_by_us;
};

static void devauth_close(struct devauth_session *session)
{
	if (!qtee_is_null(session->app) && session->loaded_by_us) {
		(void)qtee_invoke(session->app, 2, NULL, QTEE_COUNTS_PACK(0, 0, 0, 0));
	}
	QTEE_RELEASE_IF(session->app);
	QTEE_RELEASE_IF(session->loader);
	QTEE_RELEASE_IF(session->env);
	QTEE_RELEASE_IF(session->root);
	session->architecture = 0;
	session->loaded_by_us = 0;
}

static int devauth_lookup(struct devauth_session *session, QteeObject *app_out, uint32_t *arch_out)
{
	const char name[] = DEVAUTH_APP_NAME;
	uint32_t arch = 0;
	QteeObjectArg lookup[] = {
		{ .bi = { name, sizeof(name) - 1 } },
		{ .b = { &arch, sizeof(arch) } },
		{ .o = QTEE_OBJECT_NULL },
	};
	int32_t rc = qtee_invoke(session->loader, 2, lookup, QTEE_COUNTS_PACK(1, 1, 0, 1));

	if (rc)
		return -EIO;
	if (arch != 1 && arch != 2) {
		QTEE_RELEASE_IF(lookup[2].o);
		return -EOPNOTSUPP;
	}
	if (arch_out)
		*arch_out = arch;
	if (app_out)
		*app_out = lookup[2].o;
	else
		QTEE_RELEASE_IF(lookup[2].o);
	return 0;
}

static int devauth_open(struct devauth_session *session, const char *tee_path,
			const uint8_t *ta_elf, size_t ta_len, int verbose)
{
	uint32_t uid = QSEECOM_APPLOADER_UID;
	const char name[] = DEVAUTH_APP_NAME;
	QteeObject image = QTEE_OBJECT_NULL;
	void *mapped = NULL;
	size_t mapped_cap = 0;
	int ret;

	memset(session, 0, sizeof(*session));
	ret = qtee_open_path(tee_path, &session->root);
	if (ret) {
		fprintf(stderr, "xiaomi-keyboard-auth: failed to open %s: %s\n",
			tee_path, strerror(-ret));
		goto fail;
	}
	ret = qtee_client_env(session->root, &session->env);
	if (ret) {
		fprintf(stderr, "xiaomi-keyboard-auth: failed to obtain QTEE client env: %d\n", ret);
		goto fail;
	}

	QteeObjectArg svc[] = {
		{ .bi = { &uid, sizeof(uid) } },
		{ .o = QTEE_OBJECT_NULL },
	};
	int32_t rc = qtee_invoke(session->env, 0, svc, QTEE_COUNTS_PACK(1, 0, 0, 1));
	if (rc) {
		fprintf(stderr, "xiaomi-keyboard-auth: failed to open QSEECOM AppLoader: %d\n", rc);
		ret = -EIO;
		goto fail;
	}
	session->loader = svc[1].o;

	/* Reuse already-loaded devauth TA if present in QTEE. */
	if (devauth_lookup(session, &session->app, &session->architecture) == 0 &&
	    !qtee_is_null(session->app)) {
		if (verbose)
			fprintf(stderr, "xiaomi-keyboard-auth: attached to loaded devauth TA (arch=%u)\n",
				session->architecture);
		return 0;
	}

	if (!ta_elf || ta_len < 64 || memcmp(ta_elf, "\177ELF", 4) != 0) {
		fprintf(stderr, "xiaomi-keyboard-auth: invalid devauth ELF image\n");
		ret = -EINVAL;
		goto fail;
	}

	ret = qtee_alloc_memory(session->root, ta_len, &image);
	if (ret || qtee_memory_info(image, &mapped, &mapped_cap) || mapped_cap < ta_len) {
		fprintf(stderr, "xiaomi-keyboard-auth: failed to allocate QTEE memory (%zu bytes)\n",
			ta_len);
		ret = -ENOMEM;
		goto fail;
	}
	memcpy(mapped, ta_elf, ta_len);

	QteeObjectArg load[] = {
		{ .bi = { name, sizeof(name) - 1 } },
		{ .o = image },
		{ .o = QTEE_OBJECT_NULL },
	};
	rc = qtee_invoke(session->loader, 0, load, QTEE_COUNTS_PACK(1, 0, 1, 1));
	QTEE_RELEASE_IF(image);
	if (rc) {
		/* Fallback: try loadFromBuffer (op 1) if loadFromRegion is rejected. */
		char dist_name[256] = {0};
		QteeObjectArg load_buf[] = {
			{ .bi = { ta_elf, ta_len } },
			{ .bi = { name, sizeof(name) - 1 } },
			{ .b = { dist_name, sizeof(dist_name) } },
			{ .o = QTEE_OBJECT_NULL },
		};
		int32_t rc2 = qtee_invoke(session->loader, 1, load_buf,
					  QTEE_COUNTS_PACK(2, 1, 0, 1));
		if (rc2) {
			fprintf(stderr,
				"xiaomi-keyboard-auth: failed to load devauth TA (op0=%d, op1=%d)\n",
				rc, rc2);
			ret = -EIO;
			goto fail;
		}
		session->app = load_buf[3].o;
		session->loaded_by_us = 1;
	} else {
		session->app = load[2].o;
		session->loaded_by_us = 1;
	}

	if (devauth_lookup(session, NULL, &session->architecture) != 0) {
		/* Infer from ELF class (2 = 64-bit, 1 = 32-bit) if lookup fails. */
		session->architecture = (ta_elf[4] == 2) ? 2U : 1U;
	}
	if (verbose)
		fprintf(stderr, "xiaomi-keyboard-auth: loaded devauth TA (%zu bytes, arch=%u)\n",
			ta_len, session->architecture);
	return 0;

fail:
	QTEE_RELEASE_IF(image);
	devauth_close(session);
	return ret ? ret : -EIO;
}

static int devauth_compute_token(struct devauth_session *session,
				 const uint8_t uid[MIAUTH_UID_BYTES],
				 const uint8_t key_meta[MIAUTH_KEYMETA_BYTES],
				 const uint8_t challenge[MIAUTH_CHALLENGE_BYTES],
				 uint8_t token_out[MIAUTH_TOKEN_BYTES],
				 uint32_t *status_out)
{
	uint8_t req_in[MIAUTH_QSEE_BUF_BYTES];
	uint8_t rsp_in[MIAUTH_QSEE_BUF_BYTES];
	uint8_t req_out[MIAUTH_QSEE_BUF_BYTES];
	uint8_t rsp_out[MIAUTH_QSEE_BUF_BYTES];
	uint32_t offsets[4] = { 0, 0, 0, 0 };
	uint32_t is_64_bit = (session->architecture == 2U) ? 1U : 0U;

	miauth_format_request(req_in, uid, key_meta, challenge);
	memset(rsp_in, 0, sizeof(rsp_in));
	memset(req_out, 0, sizeof(req_out));
	memset(rsp_out, 0, sizeof(rsp_out));

	QteeObjectArg args[] = {
		{ .bi = { req_in, sizeof(req_in) } },
		{ .bi = { rsp_in, sizeof(rsp_in) } },
		{ .bi = { offsets, sizeof(offsets) } },
		{ .bi = { &is_64_bit, sizeof(is_64_bit) } },
		{ .b = { req_out, sizeof(req_out) } },
		{ .b = { rsp_out, sizeof(rsp_out) } },
		{ .o = QTEE_OBJECT_NULL },
		{ .o = QTEE_OBJECT_NULL },
		{ .o = QTEE_OBJECT_NULL },
		{ .o = QTEE_OBJECT_NULL },
	};

	int32_t rc = qtee_invoke(session->app, 0, args, QTEE_COUNTS_PACK(4, 2, 4, 0));
	int ret;

	if (rc) {
		ret = -EIO;
	} else {
		ret = miauth_parse_response(rsp_out, args[5].b.size, status_out, token_out);
	}

	explicit_bzero(req_in, sizeof(req_in));
	explicit_bzero(req_out, sizeof(req_out));
	explicit_bzero(rsp_out, sizeof(rsp_out));
	return ret;
}

static char read_active_slot(void)
{
	uint8_t *buf = NULL;
	size_t len = 0;
	char slot = 0;
	int fd = open("/proc/cmdline", O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		return 0;
	buf = calloc(1, 8192);
	if (buf) {
		ssize_t n = read(fd, buf, 8191);
		if (n > 0) {
			len = (size_t)n;
			buf[len] = '\0';
			slot = miauth_slot_from_cmdline((const char *)buf);
		}
		free(buf);
	}
	close(fd);
	return slot;
}

static int load_devauth_ta(const char *ta_override, const char *modem_override,
			   uint8_t **elf_out, size_t *len_out, int verbose)
{
	int ret;

	if (ta_override) {
		ret = mdt_read_regular_file(ta_override, elf_out, len_out);
		if (!ret && verbose)
			fprintf(stderr, "xiaomi-keyboard-auth: using TA file %s (%zu bytes)\n",
				ta_override, *len_out);
		return ret;
	}

	if (modem_override) {
		ret = mdt_reconstruct_from_fat(modem_override, "image", DEVAUTH_APP_NAME,
					       elf_out, len_out);
		if (!ret && verbose)
			fprintf(stderr,
				"xiaomi-keyboard-auth: reconstructed devauth from %s (%zu bytes)\n",
				modem_override, *len_out);
		return ret;
	}

	static const char *const staged_paths[] = {
		"/usr/lib/firmware/xiaomi/devauth.mbn",
		"/lib/firmware/xiaomi/devauth.mbn",
		"/usr/lib/piano-keyboard-auth/devauth.mbn",
	};
	for (size_t i = 0; i < sizeof(staged_paths) / sizeof(staged_paths[0]); i++) {
		if (mdt_read_regular_file(staged_paths[i], elf_out, len_out) == 0) {
			if (verbose)
				fprintf(stderr,
					"xiaomi-keyboard-auth: using staged TA %s (%zu bytes)\n",
					staged_paths[i], *len_out);
			return 0;
		}
	}

	char active = read_active_slot();
	const char *candidates[2];

	if (active == 'b') {
		candidates[0] = "/dev/disk/by-partlabel/modem_b";
		candidates[1] = "/dev/disk/by-partlabel/modem_a";
	} else {
		candidates[0] = "/dev/disk/by-partlabel/modem_a";
		candidates[1] = "/dev/disk/by-partlabel/modem_b";
	}

	ret = -ENOENT;
	for (size_t i = 0; i < 2; i++) {
		ret = mdt_reconstruct_from_fat(candidates[i], "image", DEVAUTH_APP_NAME,
					       elf_out, len_out);
		if (ret == 0) {
			if (verbose)
				fprintf(stderr,
					"xiaomi-keyboard-auth: reconstructed devauth from read-only %s (%zu bytes)\n",
					candidates[i], *len_out);
			return 0;
		}
	}
	fprintf(stderr, "xiaomi-keyboard-auth: could not find or reconstruct devauth TA (%s)\n",
		strerror(-ret));
	return ret;
}

static void print_usage(void)
{
	puts("xiaomi-keyboard-auth: Xiaomi Nanosic keyboard authentication daemon over /dev/tee0.");
	puts("Options:");
	puts("  --help          Show this help without accessing any device");
	puts("  --once          Handle one authentication request and exit");
	puts("  --device PATH   Kernel auth device (default: /dev/nanosic_auth)");
	puts("  --tee PATH      Linux QTEE device (default: /dev/tee0)");
	puts("  --ta PATH       Load pre-assembled devauth.mbn from PATH");
	puts("  --modem PATH    Read split devauth.mdt/.bNN read-only from FAT partition PATH");
	puts("  --verbose       Log detailed authentication progress");
}

int main(int argc, char **argv)
{
	const char *device_path = "/dev/nanosic_auth";
	const char *tee_path = "/dev/tee0";
	const char *ta_override = NULL;
	const char *modem_override = NULL;
	int once = 0;
	int verbose = 0;

	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
			print_usage();
			return 0;
		} else if (strcmp(argv[i], "--once") == 0) {
			once = 1;
		} else if (strcmp(argv[i], "--verbose") == 0 || strcmp(argv[i], "-v") == 0) {
			verbose = 1;
		} else if (strcmp(argv[i], "--device") == 0 && i + 1 < argc) {
			device_path = argv[++i];
		} else if (strcmp(argv[i], "--tee") == 0 && i + 1 < argc) {
			tee_path = argv[++i];
		} else if (strcmp(argv[i], "--ta") == 0 && i + 1 < argc) {
			ta_override = argv[++i];
		} else if (strcmp(argv[i], "--modem") == 0 && i + 1 < argc) {
			modem_override = argv[++i];
		} else {
			fprintf(stderr, "xiaomi-keyboard-auth: unknown argument: %s\n", argv[i]);
			return 2;
		}
	}

	struct sigaction sa = { 0 };
	sa.sa_handler = handle_signal;
	sigaction(SIGINT, &sa, NULL);
	sigaction(SIGTERM, &sa, NULL);

	uint8_t *ta_elf = NULL;
	size_t ta_len = 0;
	int ret = load_devauth_ta(ta_override, modem_override, &ta_elf, &ta_len, verbose);
	if (ret)
		return 1;

	struct devauth_session session;
	ret = devauth_open(&session, tee_path, ta_elf, ta_len, verbose);
	if (ret) {
		free(ta_elf);
		return 1;
	}

	int fd = open(device_path, O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "xiaomi-keyboard-auth: cannot open %s: %s\n",
			device_path, strerror(errno));
		devauth_close(&session);
		free(ta_elf);
		return 1;
	}

	if (verbose)
		fprintf(stderr, "xiaomi-keyboard-auth: listening on %s\n", device_path);

	int use_v2 = 1;
	int exit_code = 0;

	while (!stop_requested) {
		struct nanosic_auth_req_v2 req = { 0 };
		size_t want = use_v2 ? sizeof(struct nanosic_auth_req_v2) :
				       sizeof(struct nanosic_auth_req_v1);
		ssize_t n = read(fd, &req, want);

		if (n < 0) {
			if (errno == EINTR)
				continue;
			if (use_v2 && errno == EINVAL) {
				/* Older kernel exposes 32-byte uid+challenge ABI. */
				use_v2 = 0;
				if (verbose)
					fprintf(stderr,
						"xiaomi-keyboard-auth: falling back to 32-byte kernel ABI\n");
				continue;
			}
			fprintf(stderr, "xiaomi-keyboard-auth: read(%s) failed: %s\n",
				device_path, strerror(errno));
			exit_code = 1;
			break;
		}
		if ((size_t)n != want) {
			fprintf(stderr, "xiaomi-keyboard-auth: short read (%zd/%zu)\n", n, want);
			continue;
		}

		uint8_t token[MIAUTH_TOKEN_BYTES] = { 0 };
		uint32_t status = 0;
		ret = devauth_compute_token(&session, req.uid, req.key_meta, req.challenge,
					    token, &status);
		if (ret == -EIO) {
			/* Reopen QTEE session once on transport error. */
			devauth_close(&session);
			if (devauth_open(&session, tee_path, ta_elf, ta_len, verbose) == 0) {
				ret = devauth_compute_token(&session, req.uid, req.key_meta,
							    req.challenge, token, &status);
			}
		}

		if (ret) {
			fprintf(stderr,
				"xiaomi-keyboard-auth: devauth failed (ret=%d, status=0x%08x); token not sent\n",
				ret, status);
			explicit_bzero(&req, sizeof(req));
			explicit_bzero(token, sizeof(token));
			if (once) {
				exit_code = 1;
				break;
			}
			continue;
		}

		ssize_t written = write(fd, token, sizeof(token));
		explicit_bzero(&req, sizeof(req));
		explicit_bzero(token, sizeof(token));
		if (written != (ssize_t)sizeof(token)) {
			fprintf(stderr, "xiaomi-keyboard-auth: write(%s) failed: %s\n",
				device_path, written < 0 ? strerror(errno) : "short write");
			exit_code = 1;
			break;
		}
		fprintf(stderr, "xiaomi-keyboard-auth: authenticated keyboard (devauth status=0x%08x)\n",
			status);
		if (once)
			break;
	}

	close(fd);
	devauth_close(&session);
	if (ta_elf) {
		explicit_bzero(ta_elf, ta_len);
		free(ta_elf);
	}
	return exit_code;
}
