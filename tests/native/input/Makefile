# Each test runs make in its own temporary tree with the patched sources.
src := $(dir $(lastword $(MAKEFILE_LIST)))
pen := $(src)../../../linux/userspace/pen
driver := drivers/input/touchscreen/nt36532e
warnings := -Wall -Wextra -Werror
user_flags := -O2 $(warnings) -I$(pen)
touch_flags := $(user_flags) -I$(dir $(TOUCH_SOURCE))
pen_stubs := $(src)PianoPenOwnerStubs.c

owner-test: $(src)PianoPenOwnerTest.c $(pen)/piano-pen-owner.c
	$(CC) $(user_flags) $< -o $@

native-input: $(src)PianoTouchInputStatus.c
native-input: LDFLAGS += -Wl,--wrap=fopen
native-input piano-touch-view: $(TOUCH_SOURCE) $(pen_stubs)
	$(CC) $(touch_flags) $^ $(LDFLAGS) -lm -o $@

# These tests include the reader to exercise its internal functions.
PianoTouchSynTest PianoTouchLineNoiseTest PianoTouchPalmRejectionTest: %: \
	$(src)%.c $(TOUCH_SOURCE) $(pen_stubs)
	$(CC) $(touch_flags) $< $(pen_stubs) -lm -o $@

kernel_flags := -std=gnu11 -O1 -g $(warnings) -fsanitize=address,undefined \
	-fno-omit-frame-pointer -I$(src)include -I$(driver)
headers := $(wildcard $(src)include/linux/*.h)

pen-test: $(src)Nt36xxxPenTest.c $(driver)/nt36xxx-pen.c $(driver)/nt36xxx-pen.h $(headers)
	$(CC) $(kernel_flags) -Wno-sign-compare $< -o $@

# The reference always runs the filter. Keep both decoder variants in one test.
renames := $(foreach fn,size init reset process,-Dnvt_matrix_$(fn)=nvt_matrix_filtered_$(fn))
matrix-filtered.o: $(driver)/nt36xxx-matrix.c $(driver)/nt36xxx-matrix.h $(headers)
	$(CC) $(kernel_flags) -DNVT_TEST_SHORTCUT=0 $(renames) -c $< -o $@

matrix-test: $(src)Nt36xxxMatrixTest.c $(driver)/nt36xxx-matrix.c matrix-filtered.o
	$(CC) $(kernel_flags) -DNVT_TEST_SHORTCUT=1 $^ -o $@
