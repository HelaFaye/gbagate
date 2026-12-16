/* stub.ld -- NovaBoot's stub: a multiboot image (as rom/multiboot.ld), with
 * the handoff linked to run from the last 512 bytes of EWRAM and carried in
 * the image, and the payload carried as data (blob.S). */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)

MEMORY {
    ewram (rwx) : ORIGIN = 0x02000000, LENGTH = 0x3D000    /* below NB_PAYLOAD_BASE */
    tail  (rwx) : ORIGIN = 0x0203FE00, LENGTH = 0x1F0      /* NB_HANDOFF_BASE, below the report */
    iwram (rwx) : ORIGIN = 0x03000000, LENGTH = 32K
}

__stack_top = ORIGIN(iwram) + LENGTH(iwram) - 0x100;

SECTIONS {
    .text : {
        KEEP(*(.gba_crt0))
        *(.text .text.*)
        *(.rodata .rodata.*)
        . = ALIGN(4);
    } > ewram
    .data : {
        *(.data .data.*)
        . = ALIGN(4);
    } > ewram
    /* Every address from here on is spelled out: GNU ld and lld differ in
     * how they advance a region used only as a load address (AT>), and with
     * lld the footer landed on the handoff's bytes. */
    __handoff_lma = ALIGN(ADDR(.data) + SIZEOF(.data), 4);
    .handoff : AT(__handoff_lma) {
        __handoff_start = .;
        KEEP(*(.handoff))
        . = ALIGN(4);
        __handoff_end = .;
    } > tail
    .mbfoot (__handoff_lma + SIZEOF(.handoff)) : AT(__handoff_lma + SIZEOF(.handoff)) {
        KEEP(*(.mbfoot))
        __image_end__ = .;
    }
    .bss (__image_end__) (NOLOAD) : {
        __bss_start__ = .;
        *(.bss .bss.* COMMON)
        . = ALIGN(4);
        __bss_end__ = .;
    }
    /DISCARD/ : { *(.ARM.attributes) *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }
}
ASSERT(__bss_end__ <= 0x0203D000, "the stub must end below the payload it copies")
