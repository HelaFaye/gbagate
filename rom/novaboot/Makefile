# rom/novaboot/Makefile -- NovaBoot's stub and its payload (doc/MMO.md,
# "Combining with gen3-poke-multiplayer").
#
#   make -C rom/novaboot          build/novaboot/novaboot.mb (stub + resident MMO agent)
#
# Needs pret's symbols (test/mgba/fetch_symbols.sh puts them in build/ref) and
# a bare arm-none-eabi toolchain (TOOLCHAIN=clang for clang and lld). Nothing
# from a ROM goes into the build. The header's logo is left blank: the board
# borrows one at send time (rom_borrow_logo), as for the memory agent.
ROOT    := ../..
OUT     := $(ROOT)/build/novaboot
SYM     := $(ROOT)/build/ref/pokeemerald.sym

CROSS   ?= arm-none-eabi-
CC      := $(CROSS)gcc
OBJCOPY := $(CROSS)objcopy
INTERWORK := -mthumb-interwork
LIBGCC  := -lgcc
ifeq ($(TOOLCHAIN),clang)
CC      := clang --target=armv4t-none-eabi
# Clang emits a normal ARM ELF. Prefer LLVM's converter when installed,
# otherwise use the GNU ARM converter already required for the GCC build.
OBJCOPY := $(shell if command -v llvm-objcopy >/dev/null 2>&1; then echo llvm-objcopy; else echo $(CROSS)objcopy; fi)
LDX     := -fuse-ld=lld
INTERWORK :=                       # clang interworks on ARMv4T by itself
LIBGCC  :=
endif

COMMON  := -mcpu=arm7tdmi -O2 -ffreestanding -fno-builtin -nostdlib -fno-unwind-tables -fno-asynchronous-unwind-tables \
           -Wall -Wextra -I. -I$(OUT)
ARMF    := $(COMMON) -marm
THUMBF  := $(COMMON) -mthumb $(INTERWORK)

.PHONY: all clean
all: $(OUT)/novaboot.mb

$(OUT):
	@mkdir -p $@

$(OUT)/nb_syms.h: gen_syms.py $(SYM) | $(OUT)
	@python3 gen_syms.py $(SYM) $@

# ---- the resident payload ------------------------------------------------
$(OUT)/probe.elf: probe.S probe.c agent.c guards.c payload.ld nb_layout.h $(OUT)/nb_syms.h
	$(CC) $(THUMBF) $(LDX) -T payload.ld -Wl,-Map,$(OUT)/probe.map -o $@ probe.S probe.c agent.c guards.c $(LIBGCC)

$(OUT)/probe.bin: $(OUT)/probe.elf
	$(OBJCOPY) -O binary $< $@
	@wc -c < $@ | awk '{printf "probe.bin: %d bytes\n", $$1}'

# ---- the stub ---------------------------------------------------------------
$(OUT)/crt0_mb.o: ../crt0_mb.s | $(OUT)
	$(CC) -mcpu=arm7tdmi -marm -c -o $@ $<

$(OUT)/novaboot.elf: $(OUT)/crt0_mb.o stub.c handoff.S blob.S stub.ld nb_layout.h $(OUT)/nb_syms.h $(OUT)/probe.bin
	$(CC) $(ARMF) $(LDX) -T stub.ld -Wl,--gc-sections -Wl,-Map,$(OUT)/novaboot.map \
	    -DPAYLOAD_BIN='"$(abspath $(OUT)/probe.bin)"' \
	    -o $@ $(OUT)/crt0_mb.o stub.c handoff.S blob.S $(LIBGCC)

$(OUT)/novaboot.mb: $(OUT)/novaboot.elf
	$(OBJCOPY) -O binary $< $@
	@python3 $(ROOT)/tools/fix_header.py --in-place $@ >/dev/null || true
	@rm -f $@.bak
	@python3 $(ROOT)/tools/check_multiboot.py $@ | grep -v 'logo area is blank' || true
	@wc -c < $@ | awk '{printf "novaboot.mb: %d bytes\n", $$1}'

clean:
	rm -f $(OUT)/novaboot.* $(OUT)/probe.* $(OUT)/crt0_mb.o $(OUT)/nb_syms.h
