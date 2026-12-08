# Label brand artwork

Placed by the colour label layouts (`templates/labels/_brand.html`, `box_label`, `reel_wrap`,
`jobsite`, `jobsite_mono`). `api/label_brand.py` embeds each file as a data URI (wkhtmltopdf
fails the whole PDF on a broken image link), named by its stem with dashes as underscores:
`face-box.jpg` is `b.face_box`.

- `face-box.jpg` (4 x 3 in), `face-reel.jpg` (3.5 x 3.5 in): the brand's Abstract gradient,
  300 dpi. Raster on purpose: soft glows band or slow wkhtmltopdf when drawn as vectors.
- `header-jobsite.jpg` (4 in x 74 pt): the Linear gradient, gold glow top right.
- `logo-white.svg`: the stacked logo with the bulb, from the official white export.
- `wordmark-white/navy/black.svg`: the horizontal wordmark.
- `pin-*.svg`, `reel-white.svg`: line icons on a 24-unit grid, gold accent on the white ones.
- `sparkle-gold/gold-700/black.svg`: the four-point sparkle from the wordmark's i.

They come from the same masters as the print signs and labels (brand guide 2025, p.13, 14 and
25). Replace a file with one of the same proportions and the layouts pick it up.
