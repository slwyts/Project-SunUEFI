# The caller supplies the patched touch reader and the matching pen library.
OUT ?= ../../../build/runtime
TOUCH_SOURCE ?= $(error Set TOUCH_SOURCE to the patched piano-touch-view.c)
PD_SOURCE ?= $(error Set PD_SOURCE to the pinned piano-pd-locator.c)
PEN_INCLUDE ?= $(OUT)/pen-source
PEN_LIB ?= $(OUT)/pen-core/libpiano-pen-core.a
CFLAGS ?= -O2 -Wall -Wextra

PROGRAMS = $(OUT)/piano-touch-view $(OUT)/piano-pd-locator
OBJECTS = $(addsuffix .o,$(PROGRAMS)) $(addsuffix -entry.o,$(PROGRAMS))

.PHONY: all
all: $(PROGRAMS)

$(OUT):
	mkdir -p "$@"

$(OUT)/%-entry.o: %-entry.c Makefile | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) -MMD -MP -c "$<" -o "$@"

$(OUT)/piano-touch-view.o: $(TOUCH_SOURCE) Makefile | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) -I"$(PEN_INCLUDE)" -Dmain=piano_touch_view_main \
	  -MMD -MP -c "$<" -o "$@"

$(OUT)/piano-pd-locator.o: $(PD_SOURCE) Makefile | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) -Dmain=piano_pd_locator_main -MMD -MP -c "$<" -o "$@"

# Only the touch reader needs the C++ runtime used by the pen decoder.
$(OUT)/piano-touch-view: $(OUT)/piano-touch-view-entry.o $(OUT)/piano-touch-view.o $(PEN_LIB)
	$(CXX) $(LDFLAGS) $^ -lm -o "$@"

$(OUT)/piano-pd-locator: $(OUT)/piano-pd-locator-entry.o $(OUT)/piano-pd-locator.o
	$(CC) $(LDFLAGS) $^ -o "$@"

-include $(OBJECTS:.o=.d)
