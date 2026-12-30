# gbagate's own 3D models

Written by `tools/hw_models.py` (CadQuery); rerun it after changing its numbers.
Each file repeats byte for byte from the same numbers.

A model in several colours is several files, one colour each
(`<name>_<part>.step`); a footprint takes them all.

- `ESP32-S3_SuperMini[_Flat]_NOMINAL_*.step`: the HW-747 Supermini (blue board,
  copper, USB-C, chip, antenna, LEDs, buttons; on its headers, or soldered flat).
  Its holes, outline and battery pads follow two published footprints (MIT:
  github.com/9veedz/esp32s3supermini, github.com/Olyveon/esp32s3sminiTHT); the
  parts on top are placed nominally.
- `TouchPanel_2.8in_NOMINAL_*.step`: the MSP2807 (red board; the LCD stack: back
  tape 0.50, LCD 2.30, touch panel 1.20 with its bezel round the 59.45 x 45.20
  visible area; headers; the full-size SD slot with its shell open at the mouth,
  eject arm, plastic base and 9 contacts; the chips on its back), from LCDWiki's
  outline drawing (MSP2807_Size.pdf, the back view measured for the slot), the
  panel's specification (QD-TFT2803 v1.1) and a photo of the back; the slot's
  height (2.8) and the chips estimated.
- `GB-BRK-LINK-B_Plugged_NOMINAL_*.step`: GB-BRK-LINK-B on its header, its
  socket the refined GB-Link model below.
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
