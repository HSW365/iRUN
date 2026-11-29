"""iRun-only HSW365 affiliate flyer renderer. Outputs feed and Story PNGs."""
import os, sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.join(os.path.dirname(__file__), "..")
FONTS = os.path.join(ROOT, "assets", "hsw", "fonts")

def font(file, size):
    return ImageFont.truetype(os.path.join(FONTS, file), size)

def render(w, h):
    im = Image.new("RGB", (w, h), "#f5f7f2")
    glow = Image.new("RGB", (w, h), "#f5f7f2")
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-w*.25, -h*.12, w*.72, h*.42), fill="#b8f7df")
    gd.ellipse((w*.42, h*.35, w*1.25, h*.92), fill="#d9c5ff")
    glow = glow.filter(ImageFilter.GaussianBlur(int(w*.13)))
    im = Image.blend(im, glow, .78)
    d = ImageDraw.Draw(im)
    m = int(w*.075)
    small = font("space-mono-latin-700-normal.woff2", int(w*.027))
    display = font("barlow-condensed-latin-900-normal.woff2", int(w*.105))
    mid = font("barlow-condensed-latin-800-normal.woff2", int(w*.058))
    body = font("inter-latin-wght-normal.woff2", int(w*.031))
    # brand header
    d.rounded_rectangle((m, m, w-m, m+int(w*.105)), radius=int(w*.025), fill="#102a25")
    d.text((m+int(w*.035), m+int(w*.03)), "HSW365 MEDIA", font=small, fill="#79f2bd")
    tag = "PARTNER PROGRAM"
    tw = d.textlength(tag, font=small)
    d.text((w-m-int(w*.035)-tw, m+int(w*.03)), tag, font=small, fill="#ffffff")
    y = int(h*.19)
    d.text((m, y), "YOUR NETWORK.", font=display, fill="#102a25")
    y += int(h*.105)
    d.text((m, y), "YOUR OPPORTUNITY.", font=display, fill="#6a3ce8")
    y += int(h*.15)
    # commission panel
    panel = (m, y, w-m, y+int(h*.245))
    d.rounded_rectangle(panel, radius=int(w*.04), fill="#102a25")
    big = font("barlow-condensed-latin-900-normal.woff2", int(w*.27))
    d.text((m+int(w*.055), y+int(h*.005)), "20%", font=big, fill="#79f2bd")
    sub = font("barlow-condensed-latin-800-normal.woff2", int(w*.055))
    d.text((m+int(w*.07), y+int(h*.17)), "COMMISSION PER NEW SUBSCRIBER", font=sub, fill="#ffffff")
    y += int(h*.285)
    copy = [
      "Share HSW365 apps and SaaS platforms.",
      "Refer new subscribers through your affiliate link.",
      "Earn 20% commission on each qualifying new subscriber.",
      "FREE TO JOIN  ·  SUBJECT TO PROGRAM TERMS"
    ]
    for i, line in enumerate(copy):
        f = body if i < 3 else small
        color = "#203a32" if i < 3 else "#6a3ce8"
        d.ellipse((m, y+int(w*.009), m+int(w*.018), y+int(w*.027)), fill="#20b77b")
        d.text((m+int(w*.04), y), line, font=f, fill=color)
        y += int(h*(.066 if i < 3 else .075))
    # CTA
    cy = int(h*.79)
    d.rounded_rectangle((m, cy, w-m, cy+int(h*.105)), radius=int(w*.025), fill="#6a3ce8")
    cta = font("barlow-condensed-latin-900-normal.woff2", int(w*.075))
    label = "JOIN FREE AT HSW365.NET"
    tw = d.textlength(label, font=cta)
    d.text(((w-tw)/2, cy+int(h*.018)), label, font=cta, fill="#ffffff")
    d.text((m, int(h*.92)), "AFFILIATE DETAILS + TERMS: HSW365.NET/PAGES/AFFILIATES", font=small, fill="#203a32")
    return im

def main(outdir):
    os.makedirs(outdir, exist_ok=True)
    for name, size in (("affiliate-20-feed.png",(1080,1350)),("affiliate-20-story.png",(1080,1920))):
        path = os.path.join(outdir, name)
        render(*size).save(path, "PNG", optimize=True)
        print(path)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv)>1 else "out/affiliate-flyer")
