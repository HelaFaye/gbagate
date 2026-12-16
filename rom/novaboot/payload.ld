/* payload.ld -- a NovaBoot payload, linked where the stub copies it
 * (NB_PAYLOAD_BASE, nb_layout.h). Everything, .bss included, is in the
 * image: the stub copies the image and nothing clears the top of EWRAM. */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)

MEMORY {
    payload (rwx) : ORIGIN = 0x0203D000, LENGTH = 0x2E00   /* to NB_HANDOFF_BASE */
}

SECTIONS {
    .text : {
        KEEP(*(.text.start))
        *(.text .text.*)
        *(.rodata .rodata.*)
        . = ALIGN(4);
    } > payload
    .data : {
        *(.data .data.*)
        *(.bss .bss.* COMMON)
        . = ALIGN(4);
        LONG(0x444E454E)                 /* "NEND": a last word of content, so both
                                          * GNU ld and lld write .bss into the image
                                          * as zeros (lld left it out, and the
                                          * payload's stack with it) */
        __payload_end__ = .;
    } > payload
    /DISCARD/ : { *(.ARM.attributes) *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }
}
ASSERT(ADDR(.text) == 0x0203D000, "the payload's entry must be at NB_PAYLOAD_BASE")
