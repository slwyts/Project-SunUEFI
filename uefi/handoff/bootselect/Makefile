BOOTSELECT_CC ?= clang
BOOTSELECT_LD ?= ld.lld
BOOTSELECT_OBJCOPY ?= llvm-objcopy
OUT ?= out

SOURCE := $(dir $(lastword $(MAKEFILE_LIST)))
MDE_INCLUDE := $(SOURCE)../../../upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include
SPLASH_SOURCE := $(SOURCE)../../components/product-support/Library/ProductBootManagerLib
vpath %.c $(SOURCE) $(SPLASH_SOURCE)
vpath %.S $(SOURCE)

# The link order also defines the early trace ID recorded in selector.json.
SOURCES := $(addprefix $(SOURCE),Entry.S BootSelect.c BootRequest.c AndroidConsole.c \
           EarlyTrace.c EarlySplash.c EarlyKeys.c EarlyMmio.S) $(SPLASH_SOURCE)/ProductSplash.c
OBJECTS := $(addprefix $(OUT)/,$(addsuffix .o,$(basename $(notdir $(SOURCES)))))
TRACE_ID := $(shell cat $(SOURCES) | sha256sum | cut -c1-16)

# ABL enters with the MMU disabled. FDT properties are only 4-byte aligned,
# so byte-wise readers must not become unaligned 64-bit loads.
TARGET := --target=aarch64-linux-gnu
FLAGS := $(TARGET) -O2 -std=c11 -ffreestanding -fno-builtin -fno-stack-protector \
         -fno-unwind-tables -fno-asynchronous-unwind-tables -mgeneral-regs-only \
         -mstrict-align -fshort-wchar -Wall -Wextra -Werror -Wno-misleading-indentation \
         -DPIANO_EARLY_SPLASH -I$(MDE_INCLUDE) -I$(MDE_INCLUDE)/AArch64

.DELETE_ON_ERROR:
.PHONY: all
all: $(OUT)/selector.bin

$(OUT):
	mkdir -p "$@"

$(OUT)/selector.inputs: $(SOURCES) $(wildcard $(SOURCE)*.h) $(SPLASH_SOURCE)/ProductSplash.h \
                        $(SPLASH_SOURCE)/ProductSplashAssets.h $(SOURCE)BootSelect.ld $(SOURCE)Makefile | $(OUT)
	printf '%s\n' '$(TRACE_ID)' $^ > "$@"

$(OUT)/EarlyTrace.o: private FLAGS += '-DPIANO_BOOTSELECT_TRACE_ID="$(TRACE_ID)"'
$(OUT)/EarlyTrace.o: $(OUT)/selector.inputs

$(OUT)/%.o: %.c $(SOURCE)Makefile | $(OUT)
	"$(BOOTSELECT_CC)" $(FLAGS) -MMD -MP -c "$<" -o "$@"

$(OUT)/%.o: %.S $(SOURCE)Makefile | $(OUT)
	"$(BOOTSELECT_CC)" $(TARGET) -MMD -MP -c "$<" -o "$@"

$(OUT)/selector.elf: $(OBJECTS) $(SOURCE)BootSelect.ld
	"$(BOOTSELECT_LD)" -T $(SOURCE)BootSelect.ld $(OBJECTS) -o "$@"

$(OUT)/selector.bin: $(OUT)/selector.elf
	"$(BOOTSELECT_OBJCOPY)" -O binary "$<" "$@"
	# Include the alignment gap before the private stack.
	truncate -s %16 "$@"

-include $(OBJECTS:.o=.d)
