# Third-party footprints and 3D models

Kept exactly as published, at the releases pinned in `hw/parts/parts.json`;
`hw/parts/lock.json` holds each file's source URL and SHA-256, and
`python3 tools/hw_parts.py verify` checks them (CI does, in the host job).
Re-fetch with `python3 tools/hw_parts.py fetch` after changing a release.

- `kicad/`: the KiCad libraries, release 10.0.9
  (https://gitlab.com/kicad/libraries/kicad-footprints,
  https://gitlab.com/kicad/libraries/kicad-packages3D).
  Licensed CC-BY-SA 4.0 with the KiCad libraries exception
  (https://www.kicad.org/libraries/license/).
- `gekkio/`: Gekkio's KiCad libraries, commit
  043cfae686d2fdc044d74e0dc8e968f783c58ece
  (https://github.com/Gekkio/gekkio-kicad-libs), by Joonas Javanainen.
  Licensed CC-BY 4.0.

The footprints name their models as `${KICAD10_3DMODEL_DIR}/...`; to see the
models here, point that variable (Preferences, Configure Paths) at
`hw/lib/third_party/kicad`.
