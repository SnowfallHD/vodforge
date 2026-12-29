# VODForge branding

Use the [finished artwork](../assets/brand/) for current product imagery.
The [original matte artwork](../assets/brand-sources/original/approved-vf-matte-logo.png)
predates the cleaned-up exports. Keep it unchanged as the input to
[`export_brand.py`](../scripts/export_brand.py). The exporter verifies the source
before cropping the tile, mark and wordmark. Only the exported brand directory
is included in the desktop packages.

The rich mark must retain its original texture, sculpted shading, geometry and
muted lavender material. Use the tagline **Your media. Your way.**

Canonical source SHA-256:
4ea899554339f84c07366c2aa511b03fc96a077aab199a66c4779f50cd595c7f.

To regenerate the desktop assets, install Pillow and run this command from
the project root with a local font file you have permission to use.

```sh
python scripts/export_brand.py --font /path/to/Arial.ttf
```

To copy web assets too, append `--site /path/to/website`. This writes to
`public/` and `src/assets/product/` under that directory and replaces matching
files. Both parent directories must exist. It does not deploy. The font is used
only for the tagline in the social card, and its digest is recorded. The rich
wordmark and mark are original source pixels, not newly typeset or vectorized.
The exporter checks the source hash, crops exact regions, removes background
through alpha only, and proportionally resizes for platform containers. Opaque
and transparent RGB values are unchanged in the extracted masters. The app tile
adds platform margin outside the extracted tile. No AI regeneration or artwork
redrawing occurs in this export pipeline.

assets/brand/manifest.json records input/crop provenance and output hashes.
The source tile is 588x588 pixels; the 1024 platform export is an upscale, not new
detail. Original reference and extracted master pixels remain available.
assets/VODForge.icns includes Retina sizes; VODForge.ico includes 16 through 256.
The exporter traces the mark's outline, including its dark shadow, so its edges
stay smooth and no light background shows through. On light pages in the app, use
`vf-mark-light.png`, which adds a thin dark violet edge to the same mark.

The desktop header pairs vf-mark.png with typeset text: "VOD" in the theme accent and
"Forge" in white (in QML, and in the native macOS toolbar). It keeps its compact
mark-only behavior. vf-name.png is exported but not used by the app. The site uses
the original combined vf-wordmark.png.
Both build scripts include assets/brand. Website header, email mark, social card,
favicon and webmanifest use these exports. Historical product screenshots are
not edited to fake a newly installed app; refresh them from qualified builds.

Verify with tests/test_brand_assets.py, then inspect small-size sheets and the
actual website at desktop/mobile widths.
Native, site-preview, packaged and installed icon acceptance remain distinct.
Existing engineering gates and unresolved resize acceptance are not waived.


The social preview alone is monochromatic. It uses the larger approved mark
crop, downsampled to 225x197, and the original name at its native 489x108
resolution. Neither is enlarged. Grayscale preserves the source shading and
texture; a 0.3px alpha blur softens extraction edges. The original lavender
masters remain unchanged. Avoid enlarging the smaller combined lockup for the
social card, which previously produced softened detail and rough mask edges.
The asset regression also verifies that all social-preview RGB channels match.

ICNS representations use Pillow's default bicubic resizing and are checked by
RGBA round-trip regression against the export master. Source tile is 588x588;
872px artwork within the 1024 canvas is an upscale. Container fidelity does not
establish installed Dock acceptance.

Theme-specific derivatives use a monochrome tint and preserve the original
geometry, transparency and luminance. The raster masters and platform icons
stay unchanged.

## Current app and public product imagery

Public imagery uses native captures from an isolated fictional nature library.
See [current design](current-design.md) and the [UI contract](ui-components.md).
Generated images supply composition references only; they cannot stand in for an app screen.
The README's captures (seven screens per platform and theme) are in
`assets/readme/latest/`, with platform, build and SHA-256 in its manifest. The website uses the same original captures
and provides full-size editorial downloads at `/press/`. Do not use personal
library records, screenshots containing other apps, or generated UI as product proof.
The current-folder emblem is a semantic UI symbol, not a redesign of the VF brand.
