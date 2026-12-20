CC ?= clang
OBJCOPY ?= llvm-objcopy
FD_BASE ?= 0xA7100000
FD_SIZE ?= 0x300000
EMBEDDED_PAYLOAD_SIZE ?= 0

all: BootShim.bin

BootShim.elf: BootShim.S
	$(CC) --target=aarch64-linux-gnu -c $< -o $@ \
		-DFD_BASE=$(FD_BASE) -DFD_SIZE=$(FD_SIZE) \
		-DEMBEDDED_PAYLOAD_SIZE=$(EMBEDDED_PAYLOAD_SIZE)

BootShim.bin: BootShim.elf
	$(OBJCOPY) -O binary $< $@

clean:
	rm -f BootShim.elf BootShim.bin
