// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2025 Qualcomm Innovation Center, Inc. All rights reserved.
 * Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Pure-C Qualcomm QTEE Mink Object client over Linux /dev/tee0 uAPI.
 * Zero external library dependencies (built-in RFC 8949 CBOR credentials).
 */
#ifndef XIAOMI_QCOMTEE_H
#define XIAOMI_QCOMTEE_H

#include <stddef.h>
#include <stdint.h>

typedef uint32_t QteeObjectOp;
typedef uint32_t QteeObjectCounts;
typedef void *QteeObjectCxt;
typedef struct QteeObject QteeObject;
typedef union QteeObjectArg QteeObjectArg;
typedef int32_t (*QteeObjectInvoke)(QteeObjectCxt, QteeObjectOp,
				    QteeObjectArg *, QteeObjectCounts);

struct QteeObject {
	QteeObjectInvoke invoke;
	QteeObjectCxt context;
};

union QteeObjectArg {
	struct {
		void *ptr;
		size_t size;
	} b;
	struct {
		const void *ptr;
		size_t size;
	} bi;
	QteeObject o;
};

#define QTEE_OBJECT_NULL ((QteeObject){NULL, NULL})
#define QTEE_OP_RELEASE 65535U
#define QTEE_OP_RETAIN 65534U

#define QTEE_COUNTS_PACK(bi, bo, oi, oo) \
	((QteeObjectCounts)((bi) | ((bo) << 4) | ((oi) << 8) | ((oo) << 12)))
#define QTEE_COUNTS_NUM_BI(n) ((n) & 15U)
#define QTEE_COUNTS_NUM_BO(n) (((n) >> 4) & 15U)
#define QTEE_COUNTS_NUM_OI(n) (((n) >> 8) & 15U)
#define QTEE_COUNTS_NUM_OO(n) (((n) >> 12) & 15U)
#define QTEE_COUNTS_TOTAL(n) \
	(QTEE_COUNTS_NUM_BI(n) + QTEE_COUNTS_NUM_BO(n) + \
	 QTEE_COUNTS_NUM_OI(n) + QTEE_COUNTS_NUM_OO(n))

#define QTEE_OK 0
#define QTEE_ERROR 1
#define QTEE_ERROR_INVALID 2
#define QTEE_ERROR_MEM 5
#define QTEE_ERROR_BADOBJ (-92)

static inline int32_t qtee_invoke(QteeObject object, QteeObjectOp op,
				  QteeObjectArg *args, QteeObjectCounts counts)
{
	return object.invoke ? object.invoke(object.context, op, args, counts) :
			       QTEE_ERROR_BADOBJ;
}

static inline int qtee_is_null(QteeObject object)
{
	return !object.invoke;
}

static inline int32_t qtee_retain(QteeObject object)
{
	return qtee_invoke(object, QTEE_OP_RETAIN, NULL, 0);
}

static inline int32_t qtee_release(QteeObject object)
{
	return qtee_invoke(object, QTEE_OP_RELEASE, NULL, 0);
}

#define QTEE_RELEASE_IF(object) do { \
	QteeObject _qtee_rel = (object); \
	if (!qtee_is_null(_qtee_rel)) \
		qtee_release(_qtee_rel); \
	(object) = QTEE_OBJECT_NULL; \
} while (0)

/* Encode QTEE client credentials map {1: uid, 6: time_ms} in canonical CBOR. */
size_t qtee_encode_credentials_cbor(uint8_t *out, size_t capacity,
				    uint64_t uid, int64_t time_ms);

int qtee_open_path(const char *tee_path, QteeObject *root);
int qtee_open(QteeObject *root);
int qtee_client_env(QteeObject root, QteeObject *environment);
int qtee_alloc_memory(QteeObject root, size_t bytes, QteeObject *memory);
int qtee_memory_info(QteeObject memory, void **address, size_t *bytes);

#endif
