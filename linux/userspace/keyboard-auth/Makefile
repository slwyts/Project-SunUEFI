CC ?= cc
OUT ?= .
CFLAGS ?= -O2 -Wall -Wextra -Werror
override CFLAGS += -std=c11 -D_GNU_SOURCE -pthread
LDFLAGS ?=
LDLIBS ?= -pthread

SOURCES := xiaomi-keyboard-auth.c qcomtee.c mdt_elf.c miauth.c
HEADERS := qcomtee.h mdt_elf.h miauth.h
TARGET := $(OUT)/xiaomi-keyboard-auth

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(SOURCES) $(HEADERS)
	@mkdir -p $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SOURCES) $(LDFLAGS) $(LDLIBS) -o $@

clean:
	rm -f $(TARGET)
