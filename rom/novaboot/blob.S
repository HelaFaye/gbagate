@ blob.S -- the payload, carried in the stub's image as data.
    .section .rodata.nb_payload, "a"
    .align 2
    .global nb_payload
nb_payload:
    .incbin PAYLOAD_BIN
    .align 2
    .global nb_payload_end
nb_payload_end:
