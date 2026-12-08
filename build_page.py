"""Inline the Aligned logos and favicon into site/index.html (no external image requests).
The images are stored as base64 text (branding/*.png.b64) so the repo has no binary files.
  aligned-logo-dark.png.b64   logo for the dark-gray header (brand's dark-background version: white + yellow)
  aligned-logo-light.png.b64  full-color logo for white paper (printable scorecards)
  aligned-mark-128.png.b64    logomark only, used as the favicon
Source: Aligned_Logo.png (2387x375) from Aligned's brand package, background removed and re-colored per
Aligned_BrandStandards_01 (full-color-on-dark swaps yellow to white and gray to yellow)."""
import os
R = os.path.dirname(os.path.abspath(__file__))
def uri(name):
    return "data:image/png;base64," + open(os.path.join(R, "branding", name + ".png.b64")).read().strip()
t = open(os.path.join(R, "site", "template.html")).read()
for key, name in (("__LOGO_DARK__", "aligned-logo-dark"), ("__LOGO_LIGHT__", "aligned-logo-light"), ("__FAVICON__", "aligned-mark-128")):
    t = t.replace(key, uri(name))
open(os.path.join(R, "site", "index.html"), "w").write(t)
print("site/index.html", len(t), "bytes")
