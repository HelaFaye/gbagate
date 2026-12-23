# gbagate's own 3D models

Written by `tools/hw_models.py` (CadQuery); rerun it after changing its numbers.
Each file repeats byte for byte from the same numbers.

- `ESP32-S3_SuperMini*_NOMINAL.step`, `TouchPanel_2.8in_NOMINAL.step`,
  `GB-BRK-LINK-B_Plugged_NOMINAL.step`: drawn here from nominal dimensions
  (`hw/parts/parts.json`); replaced by measured ones when the parts are measured.
- `gba_linkport_touched_{shell,body,gold}.step`: GB-Link's GBA link port model,
  touched up. A derived work of `libraries/gba_linkport Libraries/gba_linkport-Body.step`
  in GB-Link/GB-Link-USB-DIY at 863308130fbf8d8bdd4a45ba7dfd8e4bc11b35b8 (by
  fairy0715), under its MIT licence: Copyright (c) 2023 agtbaskara, Copyright (c)
  2026 fairy0715; the licence's text is in `../third_party/gblink_diy/LICENSE`.
  Changed only by taking material away and colouring what is left: cut, the
  opening (the sheet's whole inside) around the tongue and the tongue's setback
  (Andrew May's "GBA link port" drawing, 2001), C-shaped latch slots, dimples,
  three rear contact slots and the shell's last 0.8 mm at the back (sellers'
  photos); the rest split into a
  0.4 mm shell following their outline, the plastic body and block, and gold
  (contacts, the blades in the rear slots, pins). See `tools/hw_models.py`.
