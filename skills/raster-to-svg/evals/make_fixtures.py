from PIL import Image, ImageDraw, ImageFont
S = 4
def logo():
    W = 512*S
    im = Image.new("RGBA", (W, W), (255,255,255,0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([40*S, 40*S, 472*S, 472*S], radius=96*S, fill="#1d3557")
    d.ellipse([116*S, 116*S, 396*S, 396*S], fill="#f4a261")
    d.polygon([(214*S,180*S),(214*S,332*S),(340*S,256*S)], fill="#1d3557")
    im.resize((512,512), Image.LANCZOS).save("logo.png")
def badge():
    W = 384*S
    im = Image.new("RGB", (W, W), "white")
    d = ImageDraw.Draw(im)
    d.ellipse([32*S,32*S,352*S,352*S], fill="#2a9d8f")
    d.line([(112*S,196*S),(168*S,252*S),(276*S,140*S)], fill="white", width=34*S, joint="curve")
    for x,y in [(112,196),(276,140)]:
        d.ellipse([(x-17)*S,(y-17)*S,(x+17)*S,(y+17)*S], fill="white")
    im.resize((384,384), Image.LANCZOS).save("badge.png")
def diagram():
    W,H = 960, 400
    im = Image.new("RGB", (W*S, H*S), "white")
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 30*S)
    fs = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 22*S)
    boxes = [(40,"Upload"),(360,"Validate"),(680,"Publish")]
    for x,label in boxes:
        d.rounded_rectangle([x*S,140*S,(x+240)*S,260*S], radius=18*S, fill="#dbeafe", outline="#1e3a8a", width=4*S)
        d.text(((x+120)*S, 200*S), label, font=f, fill="#111827", anchor="mm")
    for x in (280, 600):
        d.line([(x+6)*S,200*S,(x+64)*S,200*S], fill="#374151", width=5*S)
        d.polygon([((x+74)*S,200*S),((x+56)*S,188*S),((x+56)*S,212*S)], fill="#374151")
    d.text((480*S, 70*S), "Release flow", font=f, fill="#111827", anchor="mm")
    d.text((480*S, 330*S), "fails go back to Upload", font=fs, fill="#6b7280", anchor="mm")
    im.resize((W,H), Image.LANCZOS).save("flowchart.png")
logo(); badge(); diagram()
