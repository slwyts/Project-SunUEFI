// SPDX-License-Identifier: BSD-3-Clause
/* Copyright (c) 2026 slwyts <slwyts@tuta.io>
 *
 * Pure-C QTEE Mink Object transport using only the standard Linux /dev/tee0
 * TEE_IOC_OBJECT_INVOKE / TEE_IOC_SHM_ALLOC / TEE_IOC_SUPPL_* uAPI.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <linux/tee.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/time.h>
#include <unistd.h>

#include "qcomtee.h"

/* Fallback definitions if building against older kernel headers.
 * Values must match upstream Linux include/uapi/linux/tee.h.
 */
#ifndef TEE_IMPL_ID_QTEE
#define TEE_IMPL_ID_QTEE 4
#endif
#ifndef TEE_GEN_CAP_OBJREF
#define TEE_GEN_CAP_OBJREF (1 << 4)
#endif
#ifndef TEE_OBJREF_NULL
#define TEE_OBJREF_NULL ((__u64)(-1))
#endif
#ifndef TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_INPUT
#define TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_INPUT 8
#define TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_OUTPUT 9
#define TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_INOUT 10
#define TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INPUT 11
#define TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_OUTPUT 12
#define TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INOUT 13
#endif
#ifndef TEE_IOC_OBJECT_INVOKE
struct tee_ioctl_object_invoke_arg {
	__u64 id;
	__u32 op;
	__u32 ret;
	__u32 num_params;
	__u32 reserved;
	struct tee_ioctl_param params[];
};
#define TEE_IOC_OBJECT_INVOKE _IOR(TEE_IOC_MAGIC, TEE_IOC_BASE + 10, struct tee_ioctl_buf_data)
#endif

enum {
	REF_TEE = 1,
	REF_USER = 2,
	REF_MEMORY = 4,
	PARAMS = 60,
	CALLBACK_BYTES = 4096,
};

enum object_kind {
	KIND_ROOT,
	KIND_REMOTE,
	KIND_MEMORY,
};

struct tee_context;

struct tee_object {
	atomic_uint references;
	struct tee_context *context;
	enum object_kind kind;
	uint64_t id;
	int fd;
	void *address;
	size_t bytes;
	struct tee_object *next;
};

struct callback_entry {
	uint64_t id;
	QteeObject object;
	struct callback_entry *next;
};

struct tee_context {
	atomic_uint references;
	atomic_int stopping;
	atomic_int failed;
	int fd;
	pthread_t thread;
	pthread_mutex_t mutex;
	uint64_t next_callback;
	struct callback_entry *callbacks;
	struct tee_object *memories;
};

static int32_t object_invoke(QteeObjectCxt data, QteeObjectOp op,
			     QteeObjectArg *args, QteeObjectCounts counts);
static void context_put(struct tee_context *context);

static void context_get(struct tee_context *context)
{
	atomic_fetch_add(&context->references, 1);
}

static void context_shutdown(struct tee_context *context)
{
	if (atomic_exchange(&context->stopping, 1))
		return;
	pthread_cancel(context->thread);
	pthread_join(context->thread, NULL);
	close(context->fd);
	context->fd = -1;
	atomic_store(&context->failed, 1);
	while (context->callbacks) {
		struct callback_entry *entry = context->callbacks;

		context->callbacks = entry->next;
		qtee_release(entry->object);
		free(entry);
		context_put(context);
	}
}

static int tee_call(struct tee_context *context, unsigned long op, void *arg)
{
	if (atomic_load(&context->failed))
		return -ENODEV;
	return ioctl(context->fd, op, arg) < 0 ? -errno : 0;
}

static QteeObject object_new(struct tee_context *context, enum object_kind kind,
			     uint64_t id)
{
	struct tee_object *object = calloc(1, sizeof(*object));

	if (!object)
		return QTEE_OBJECT_NULL;
	atomic_init(&object->references, 1);
	object->context = context;
	object->kind = kind;
	object->id = id;
	object->fd = -1;
	context_get(context);
	return (QteeObject){ object_invoke, object };
}

static void remote_release(struct tee_context *context, uint64_t id)
{
	struct tee_ioctl_object_invoke_arg arg = {
		.id = id,
		.op = QTEE_OP_RELEASE,
	};
	struct tee_ioctl_buf_data data = {
		.buf_ptr = (uintptr_t)&arg,
		.buf_len = sizeof(arg),
	};

	if (tee_call(context, TEE_IOC_OBJECT_INVOKE, &data))
		atomic_store(&context->failed, 1);
}

static void callback_remove(struct tee_context *context, uint64_t id)
{
	struct callback_entry *removed = NULL;

	pthread_mutex_lock(&context->mutex);
	for (struct callback_entry **it = &context->callbacks; *it; it = &(*it)->next) {
		if ((*it)->id == id) {
			removed = *it;
			*it = removed->next;
			break;
		}
	}
	pthread_mutex_unlock(&context->mutex);
	if (removed) {
		qtee_release(removed->object);
		free(removed);
		context_put(context);
	}
}

static QteeObject callback_find(struct tee_context *context, uint64_t id)
{
	QteeObject object = QTEE_OBJECT_NULL;

	pthread_mutex_lock(&context->mutex);
	for (struct callback_entry *it = context->callbacks; it; it = it->next) {
		if (it->id == id) {
			object = it->object;
			qtee_retain(object);
			break;
		}
	}
	pthread_mutex_unlock(&context->mutex);
	return object;
}

static int object_encode(struct tee_context *context, QteeObject object,
			 struct tee_ioctl_param *param, uint64_t *exported)
{
	param->a = TEE_OBJREF_NULL;
	if (qtee_is_null(object))
		return 0;
	if (object.invoke == object_invoke) {
		struct tee_object *handle = object.context;

		if (handle->context != context || handle->kind == KIND_ROOT)
			return -EINVAL;
		param->a = handle->id;
		param->b = handle->kind == KIND_MEMORY ? REF_MEMORY : REF_TEE;
		return 0;
	}

	struct callback_entry *entry = calloc(1, sizeof(*entry));
	if (!entry)
		return -ENOMEM;
	if (qtee_retain(object)) {
		free(entry);
		return -EINVAL;
	}
	entry->object = object;
	context_get(context);
	pthread_mutex_lock(&context->mutex);
	if (context->next_callback == UINT64_MAX) {
		pthread_mutex_unlock(&context->mutex);
		qtee_release(object);
		free(entry);
		context_put(context);
		return -EOVERFLOW;
	}
	entry->id = ++context->next_callback;
	entry->next = context->callbacks;
	context->callbacks = entry;
	pthread_mutex_unlock(&context->mutex);
	param->a = entry->id;
	param->b = REF_USER;
	*exported = entry->id;
	return 0;
}

static QteeObject object_decode(struct tee_context *context,
				const struct tee_ioctl_param *param)
{
	if (param->a == TEE_OBJREF_NULL)
		return QTEE_OBJECT_NULL;
	if (param->b == REF_TEE)
		return object_new(context, KIND_REMOTE, param->a);
	if (param->b == REF_USER)
		return callback_find(context, param->a);
	if (param->b != REF_MEMORY)
		return QTEE_OBJECT_NULL;

	QteeObject object = QTEE_OBJECT_NULL;
	pthread_mutex_lock(&context->mutex);
	for (struct tee_object *mem = context->memories; mem; mem = mem->next) {
		if (mem->id == param->a) {
			atomic_fetch_add(&mem->references, 1);
			object = (QteeObject){ object_invoke, mem };
			break;
		}
	}
	pthread_mutex_unlock(&context->mutex);
	return object;
}

static int invoke_remote(struct tee_object *object, QteeObjectOp op,
			 QteeObjectArg *args, QteeObjectCounts counts)
{
	_Alignas(8) uint8_t message[sizeof(struct tee_ioctl_object_invoke_arg) +
				    PARAMS * sizeof(struct tee_ioctl_param)] = {0};
	struct tee_ioctl_object_invoke_arg *arg = (void *)message;
	struct tee_ioctl_param *params = arg->params;
	struct tee_context *context = object->context;
	uint64_t exported[PARAMS] = {0};
	unsigned int bi = QTEE_COUNTS_NUM_BI(counts);
	unsigned int bo = QTEE_COUNTS_NUM_BO(counts);
	unsigned int oi = QTEE_COUNTS_NUM_OI(counts);
	unsigned int total = QTEE_COUNTS_TOTAL(counts);
	int result = -EINVAL;

	if ((counts & ~65535U) || total > PARAMS || (total && !args) || op >= QTEE_OP_RETAIN)
		return -EINVAL;

	arg->id = object->id;
	arg->op = op;
	arg->num_params = total;

	for (unsigned int i = 0; i < total; i++) {
		struct tee_ioctl_param *p = &params[i];

		if (i < bi + bo) {
			if (args[i].b.size && !args[i].b.ptr) {
				result = -EINVAL;
				goto rollback;
			}
			p->attr = i < bi ? TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_INPUT :
					   TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_OUTPUT;
			p->a = (uintptr_t)args[i].b.ptr;
			p->b = args[i].b.size;
		} else if (i < bi + bo + oi) {
			p->attr = TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INPUT;
			result = object_encode(context, args[i].o, p, &exported[i]);
			if (result)
				goto rollback;
		} else {
			p->attr = TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_OUTPUT;
			args[i].o = QTEE_OBJECT_NULL;
		}
	}

	struct tee_ioctl_buf_data data = {
		.buf_ptr = (uintptr_t)message,
		.buf_len = sizeof(*arg) + total * sizeof(params[0]),
	};
	result = tee_call(context, TEE_IOC_OBJECT_INVOKE, &data);
	if (result) {
		atomic_store(&context->failed, 1);
		return result;
	}
	if (arg->ret)
		return (int32_t)arg->ret;

	result = 0;
	for (unsigned int i = bi; i < bi + bo; i++) {
		if (params[i].b > args[i].b.size)
			result = -EMSGSIZE;
		else
			args[i].b.size = params[i].b;
	}
	for (unsigned int i = bi + bo + oi; i < total; i++) {
		args[i].o = object_decode(context, &params[i]);
		if (params[i].a != TEE_OBJREF_NULL && qtee_is_null(args[i].o)) {
			if (params[i].b == REF_TEE)
				remote_release(context, params[i].a);
			result = -ENOMEM;
		}
	}
	if (result) {
		for (unsigned int i = bi + bo + oi; i < total; i++)
			QTEE_RELEASE_IF(args[i].o);
	}
	return result;

rollback:
	for (unsigned int i = 0; i < total; i++) {
		if (exported[i])
			callback_remove(context, exported[i]);
	}
	return result;
}

static int32_t object_invoke(QteeObjectCxt data, QteeObjectOp op,
			     QteeObjectArg *args, QteeObjectCounts counts)
{
	struct tee_object *object = data;
	struct tee_context *context = object->context;

	if (op == QTEE_OP_RETAIN) {
		atomic_fetch_add(&object->references, 1);
		return 0;
	}
	if (op != QTEE_OP_RELEASE)
		return object->kind == KIND_MEMORY ?
			       -EINVAL :
			       invoke_remote(object, op, args, counts);

	pthread_mutex_lock(&context->mutex);
	if (atomic_fetch_sub(&object->references, 1) != 1) {
		pthread_mutex_unlock(&context->mutex);
		return 0;
	}
	if (object->kind == KIND_MEMORY) {
		for (struct tee_object **it = &context->memories; *it; it = &(*it)->next) {
			if (*it == object) {
				*it = object->next;
				break;
			}
		}
	}
	pthread_mutex_unlock(&context->mutex);

	if (object->kind == KIND_ROOT)
		context_shutdown(context);
	if (object->kind == KIND_REMOTE)
		remote_release(context, object->id);
	if (object->kind == KIND_MEMORY) {
		munmap(object->address, object->bytes);
		close(object->fd);
	}
	free(object);
	context_put(context);
	return 0;
}

static int callback_request(struct tee_context *context, int cancellable)
{
	union {
		struct tee_iocl_supp_recv_arg receive;
		struct tee_iocl_supp_send_arg send;
	} *header;
	_Alignas(8) uint8_t message[sizeof(*header) + (PARAMS + 1) * sizeof(struct tee_ioctl_param)] = {0};
	_Alignas(8) uint8_t input[CALLBACK_BYTES] = {0};
	QteeObjectArg args[PARAMS] = {0};
	void *allocated[PARAMS] = {0};
	size_t capacities[PARAMS] = {0};
	uint64_t exported[PARAMS] = {0};
	unsigned int bi = 0, bo = 0, oi = 0, oo = 0, total;
	QteeObject callback = QTEE_OBJECT_NULL;
	int result;

	header = (void *)message;
	struct tee_ioctl_param *params = (void *)(message + sizeof(*header));
	struct tee_ioctl_buf_data data = {
		.buf_ptr = (uintptr_t)message,
		.buf_len = sizeof(message),
	};

	header->receive.num_params = PARAMS + 1;
	params[0] = (struct tee_ioctl_param){
		.attr = TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INOUT | TEE_IOCTL_PARAM_ATTR_META,
		.a = (uintptr_t)input,
		.b = sizeof(input),
	};

	if (cancellable) {
		pthread_setcanceltype(PTHREAD_CANCEL_ASYNCHRONOUS, NULL);
		pthread_setcancelstate(PTHREAD_CANCEL_ENABLE, NULL);
	}
	result = ioctl(context->fd, TEE_IOC_SUPPL_RECV, &data);
	if (cancellable)
		pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, NULL);
	if (result < 0)
		return -errno;

	if (!header->receive.num_params || header->receive.num_params > PARAMS + 1)
		return -EPROTO;
	if (params[0].attr != (TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INOUT | TEE_IOCTL_PARAM_ATTR_META))
		return -EPROTO;

	uint64_t id = params[0].a;
	uint64_t request = params[0].b;
	uint32_t op = header->receive.func;
	total = header->receive.num_params - 1;
	if (op == QTEE_OP_RELEASE) {
		callback_remove(context, id);
		return 0;
	}

	callback = callback_find(context, id);
	result = qtee_is_null(callback) ? QTEE_ERROR_BADOBJ : 0;
	for (unsigned int i = 0; i < total; i++) {
		struct tee_ioctl_param *p = &params[i + 1];

		switch (p->attr) {
		case TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_INPUT:
			if (bo || oi || oo || ++bi > 15 || p->a < (uintptr_t)input ||
			    p->a - (uintptr_t)input > sizeof(input) ||
			    p->b > sizeof(input) - (p->a - (uintptr_t)input)) {
				result = QTEE_ERROR_INVALID;
				break;
			}
			args[i].b.ptr = (void *)(uintptr_t)p->a;
			args[i].b.size = p->b;
			break;
		case TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_OUTPUT:
			if (oi || oo || ++bo > 15 || p->b > CALLBACK_BYTES) {
				result = QTEE_ERROR_INVALID;
				break;
			}
			allocated[i] = calloc(1, p->b ? p->b : 1);
			capacities[i] = p->b;
			args[i].b.ptr = allocated[i];
			args[i].b.size = p->b;
			if (!allocated[i])
				result = QTEE_ERROR_MEM;
			break;
		case TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INPUT:
			if (oo || ++oi > 15)
				result = QTEE_ERROR_INVALID;
			args[i].o = object_decode(context, p);
			if (p->a != TEE_OBJREF_NULL && qtee_is_null(args[i].o)) {
				if (p->b == REF_TEE)
					remote_release(context, p->a);
				result = QTEE_ERROR_MEM;
			}
			break;
		case TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_OUTPUT:
			if (++oo > 15)
				result = QTEE_ERROR_INVALID;
			break;
		default:
			result = QTEE_ERROR_INVALID;
		}
	}

	if (!result)
		result = qtee_invoke(callback, op, args, QTEE_COUNTS_PACK(bi, bo, oi, oo));
	if (!result) {
		for (unsigned int i = 0; i < total; i++) {
			struct tee_ioctl_param *p = &params[i + 1];

			if (p->attr == TEE_IOCTL_PARAM_ATTR_TYPE_UBUF_OUTPUT) {
				if (args[i].b.size > p->b || (args[i].b.size && !args[i].b.ptr)) {
					result = QTEE_ERROR_INVALID;
					break;
				}
				p->a = (uintptr_t)args[i].b.ptr;
				p->b = args[i].b.size;
			} else if (p->attr == TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_OUTPUT) {
				if (object_encode(context, args[i].o, p, &exported[i])) {
					result = QTEE_ERROR_MEM;
					break;
				}
			}
		}
	}

	header->send.ret = result;
	header->send.num_params = result ? 1 : total + 1;
	params[0] = (struct tee_ioctl_param){
		.attr = TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_OUTPUT | TEE_IOCTL_PARAM_ATTR_META,
		.a = request,
	};
	data.buf_len = sizeof(*header) + header->send.num_params * sizeof(params[0]);
	if (ioctl(context->fd, TEE_IOC_SUPPL_SEND, &data) < 0)
		atomic_store(&context->failed, 1);

	for (unsigned int i = 0; i < total; i++) {
		if (exported[i] && result)
			callback_remove(context, exported[i]);
		if (params[i + 1].attr == TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_INPUT ||
		    params[i + 1].attr == TEE_IOCTL_PARAM_ATTR_TYPE_OBJREF_OUTPUT)
			QTEE_RELEASE_IF(args[i].o);
		if (allocated[i]) {
			explicit_bzero(allocated[i], capacities[i]);
			free(allocated[i]);
		}
	}
	QTEE_RELEASE_IF(callback);
	explicit_bzero(input, sizeof(input));
	return 0;
}

static void context_destroy(struct tee_context *context)
{
	if (context->fd >= 0)
		close(context->fd);
	pthread_mutex_destroy(&context->mutex);
	free(context);
}

static void *callback_worker(void *data)
{
	struct tee_context *context = data;

	pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, NULL);
	while (!atomic_load(&context->stopping)) {
		int result = callback_request(context, 1);

		if (result && result != -EINTR) {
			atomic_store(&context->failed, 1);
			break;
		}
	}
	return NULL;
}

static void context_put(struct tee_context *context)
{
	if (atomic_fetch_sub(&context->references, 1) != 1)
		return;
	context_destroy(context);
}

int qtee_open_path(const char *tee_path, QteeObject *output)
{
	struct tee_ioctl_version_data version = {0};
	struct tee_context *context = calloc(1, sizeof(*context));
	int result = -ENOMEM;

	*output = QTEE_OBJECT_NULL;
	if (!context)
		return result;
	context->fd = open(tee_path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
	if (context->fd < 0) {
		result = -errno;
		goto failed;
	}
	if (ioctl(context->fd, TEE_IOC_VERSION, &version) < 0) {
		result = -errno;
		goto failed;
	}
	if (version.impl_id != TEE_IMPL_ID_QTEE || !(version.gen_caps & TEE_GEN_CAP_OBJREF)) {
		result = -EOPNOTSUPP;
		goto failed;
	}
	result = pthread_mutex_init(&context->mutex, NULL);
	if (result) {
		result = -result;
		goto failed;
	}
	atomic_init(&context->references, 0);
	atomic_init(&context->stopping, 0);
	atomic_init(&context->failed, 0);

	QteeObject root = object_new(context, KIND_ROOT, TEE_OBJREF_NULL);
	if (qtee_is_null(root)) {
		result = -ENOMEM;
		pthread_mutex_destroy(&context->mutex);
		goto failed;
	}

	sigset_t blocked, previous;
	sigfillset(&blocked);
	result = pthread_sigmask(SIG_BLOCK, &blocked, &previous);
	if (result) {
		free(root.context);
		pthread_mutex_destroy(&context->mutex);
		result = -result;
		goto failed;
	}
	result = pthread_create(&context->thread, NULL, callback_worker, context);
	pthread_sigmask(SIG_SETMASK, &previous, NULL);
	if (result) {
		free(root.context);
		pthread_mutex_destroy(&context->mutex);
		result = -result;
		goto failed;
	}
	*output = root;
	return 0;

failed:
	if (context->fd >= 0)
		close(context->fd);
	free(context);
	return result;
}

int qtee_open(QteeObject *output)
{
	return qtee_open_path("/dev/tee0", output);
}

/* RFC 8949 minimal integer encoder (major type 0 = uint, 1 = nint). */
static size_t cbor_put_head(uint8_t *out, size_t cap, uint8_t major, uint64_t val)
{
	uint8_t hi = (uint8_t)(major << 5);

	if (val <= 23) {
		if (cap < 1)
			return 0;
		out[0] = (uint8_t)(hi | val);
		return 1;
	}
	if (val <= UINT8_MAX) {
		if (cap < 2)
			return 0;
		out[0] = (uint8_t)(hi | 24);
		out[1] = (uint8_t)val;
		return 2;
	}
	if (val <= UINT16_MAX) {
		if (cap < 3)
			return 0;
		out[0] = (uint8_t)(hi | 25);
		out[1] = (uint8_t)(val >> 8);
		out[2] = (uint8_t)val;
		return 3;
	}
	if (val <= UINT32_MAX) {
		if (cap < 5)
			return 0;
		out[0] = (uint8_t)(hi | 26);
		out[1] = (uint8_t)(val >> 24);
		out[2] = (uint8_t)(val >> 16);
		out[3] = (uint8_t)(val >> 8);
		out[4] = (uint8_t)val;
		return 5;
	}
	if (cap < 9)
		return 0;
	out[0] = (uint8_t)(hi | 27);
	for (int i = 0; i < 8; i++)
		out[1 + i] = (uint8_t)(val >> (56 - 8 * i));
	return 9;
}

size_t qtee_encode_credentials_cbor(uint8_t *out, size_t capacity,
				    uint64_t uid, int64_t time_ms)
{
	size_t pos = 0, n;

	/* Map of 2 entries: { 1: uint(uid), 6: int(time_ms) } */
	if (capacity < 4)
		return 0;
	out[pos++] = 0xa2; /* map(2) */
	out[pos++] = 0x01; /* key 1 */
	n = cbor_put_head(out + pos, capacity - pos, 0, uid);
	if (!n)
		return 0;
	pos += n;
	if (pos >= capacity)
		return 0;
	out[pos++] = 0x06; /* key 6 */
	if (time_ms >= 0) {
		n = cbor_put_head(out + pos, capacity - pos, 0, (uint64_t)time_ms);
	} else {
		uint64_t neg = (uint64_t)(-(time_ms + 1));
		n = cbor_put_head(out + pos, capacity - pos, 1, neg);
	}
	if (!n)
		return 0;
	pos += n;
	return pos;
}

struct credentials_cb {
	atomic_uint references;
	uint8_t encoded[64];
	size_t bytes;
};

static int32_t credentials_invoke(QteeObjectCxt data, QteeObjectOp op,
				  QteeObjectArg *args, QteeObjectCounts counts)
{
	struct credentials_cb *creds = data;

	if (op == QTEE_OP_RETAIN) {
		atomic_fetch_add(&creds->references, 1);
		return 0;
	}
	if (op == QTEE_OP_RELEASE) {
		if (atomic_fetch_sub(&creds->references, 1) == 1) {
			explicit_bzero(creds, sizeof(*creds));
			free(creds);
		}
		return 0;
	}
	if (op == 0 && counts == QTEE_COUNTS_PACK(0, 1, 0, 0) &&
	    args[0].b.size >= sizeof(size_t)) {
		memcpy(args[0].b.ptr, &creds->bytes, sizeof(size_t));
		args[0].b.size = sizeof(size_t);
		return 0;
	}
	if (op == 1 && counts == QTEE_COUNTS_PACK(1, 1, 0, 0) &&
	    args[0].b.size == sizeof(uint64_t)) {
		uint64_t offset;

		memcpy(&offset, args[0].b.ptr, sizeof(offset));
		if (offset > creds->bytes)
			return QTEE_ERROR_INVALID;
		size_t bytes = creds->bytes - offset;
		if (bytes > args[1].b.size)
			bytes = args[1].b.size;
		memcpy(args[1].b.ptr, creds->encoded + offset, bytes);
		args[1].b.size = bytes;
		return 0;
	}
	return QTEE_ERROR_INVALID;
}

int qtee_client_env(QteeObject root, QteeObject *environment)
{
	struct credentials_cb *creds = calloc(1, sizeof(*creds));
	struct timeval now;

	*environment = QTEE_OBJECT_NULL;
	if (root.invoke != object_invoke ||
	    ((struct tee_object *)root.context)->kind != KIND_ROOT) {
		free(creds);
		return -EINVAL;
	}
	if (!creds)
		return -ENOMEM;

	atomic_init(&creds->references, 1);
	QteeObject callback = { credentials_invoke, creds };
	int result = -EIO;
	if (gettimeofday(&now, NULL))
		goto done;

	int64_t time_ms = (int64_t)now.tv_sec * 1000 + now.tv_usec / 1000;
	creds->bytes = qtee_encode_credentials_cbor(creds->encoded, sizeof(creds->encoded),
						    (uint64_t)getuid(), time_ms);
	if (!creds->bytes)
		goto done;

	QteeObjectArg args[] = {
		{ .o = callback },
		{ .o = QTEE_OBJECT_NULL },
	};
	result = qtee_invoke(root, 2, args, QTEE_COUNTS_PACK(0, 0, 1, 1));
	if (!result)
		*environment = args[1].o;
done:
	qtee_release(callback);
	return result;
}

int qtee_alloc_memory(QteeObject root, size_t bytes, QteeObject *output)
{
	*output = QTEE_OBJECT_NULL;
	if (root.invoke != object_invoke || !bytes)
		return -EINVAL;
	struct tee_object *owner = root.context;
	struct tee_context *context = owner->context;
	if (owner->kind != KIND_ROOT || atomic_load(&context->failed))
		return -ENODEV;

	struct tee_ioctl_shm_alloc_data alloc = { .size = bytes };
	int fd = ioctl(context->fd, TEE_IOC_SHM_ALLOC, &alloc);
	if (fd < 0)
		return -errno;

	int result = -EMSGSIZE;
	if (alloc.size < bytes || alloc.size > SIZE_MAX || alloc.id < 0)
		goto failed;
	if (fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) {
		result = -errno;
		goto failed;
	}
	void *address = mmap(NULL, alloc.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (address == MAP_FAILED) {
		result = -errno;
		goto failed;
	}

	QteeObject object = object_new(context, KIND_MEMORY, alloc.id);
	if (qtee_is_null(object)) {
		result = -ENOMEM;
		munmap(address, alloc.size);
		goto failed;
	}
	struct tee_object *mem = object.context;
	mem->fd = fd;
	mem->address = address;
	mem->bytes = alloc.size;
	pthread_mutex_lock(&context->mutex);
	mem->next = context->memories;
	context->memories = mem;
	pthread_mutex_unlock(&context->mutex);
	*output = object;
	return 0;

failed:
	close(fd);
	return result;
}

int qtee_memory_info(QteeObject object, void **address, size_t *bytes)
{
	if (object.invoke != object_invoke)
		return -EINVAL;
	struct tee_object *mem = object.context;
	if (mem->kind != KIND_MEMORY)
		return -EINVAL;
	*address = mem->address;
	*bytes = mem->bytes;
	return 0;
}
