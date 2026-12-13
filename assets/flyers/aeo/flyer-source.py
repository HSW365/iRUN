from PIL import Image, ImageDraw, ImageFont, ImageFilter
import qrcode, sys
F='/usr/share/fonts/opentype/inter/'; SERIF='/tmp/IS.ttf'
BG=(11,11,14); PANEL=(22,22,27); LINE=(44,44,52); CREAM=(239,233,220); MUTED=(160,154,144); RED=(255,59,48)
LINK='https://hsw365.github.io/HSW365MEDIA/agency/aeo.html?src=ig'
LOGO='/home/user/agency/logo.png'
def f(n,s): return ImageFont.truetype(SERIF if n=='serif' else F+n+'.otf', int(s))
def wrap(d,t,fo,w):
    out=[];cur=''
    for wd in t.split():
        x=(cur+' '+wd).strip()
        if d.textlength(x,font=fo)<=w: cur=x
        else: out.append(cur);cur=wd
    out.append(cur);return out
def track(d,xy,t,fo,fill,sp,anchor='la'):
    x,y=xy
    if anchor.startswith('r'):
        x-=sum(d.textlength(c,font=fo)+sp for c in t)-sp
    for c in t: d.text((x,y),c,font=fo,fill=fill); x+=d.textlength(c,font=fo)+sp
def logo(h):
    im=Image.open(LOGO).convert('RGBA'); return im.resize((int(im.width*h/im.height),h),Image.LANCZOS)
def qr(px):
    q=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H,border=0,box_size=10);q.add_data(LINK);q.make()
    return q.make_image(fill_color=(11,11,14),back_color=(255,255,255)).convert('RGB').resize((px,px),Image.NEAREST)
def glow(im,W,H,cx,cy,r):
    g=Image.new('RGB',(W,H),BG);gd=ImageDraw.Draw(g);gd.ellipse((cx-r,cy-r,cx+r,cy+r),fill=(70,14,12))
    g=g.filter(ImageFilter.GaussianBlur(r*0.55));return Image.blend(im,g,1.0)
def build(W,H,M,top,S,out):
    im=Image.new('RGB',(W,H),BG); im=glow(im,W,H,int(W*0.85),int(H*0.2),int(W*0.45)); d=ImageDraw.Draw(im)
    lg=logo(int(96*S)); im.paste(lg,(M,top),lg)
    track(d,(W-M,top+int(18*S)),'FREE AI VISIBILITY AUDIT',f('Inter-SemiBold',16*S),CREAM,3.5*S,'ra')
    track(d,(W-M,top+int(48*S)),'@HOODSTAR365',f('Inter-Medium',15*S),MUTED,2.5*S,'ra')
    y=top+int(130*S); d.line((M,y,W-M,y),fill=LINE,width=2)
    y+=int(40*S)
    hs=f('serif',92*S)
    for i,l in enumerate(['Your customers ask AI','who to call.']):
        d.text((M,y),l,font=hs,fill=CREAM); y+=int(92*S)
    hi=ImageFont.truetype(SERIF,int(92*S)) 
    d.text((M,y),'Does it say your name?',font=hs,fill=RED); y+=int(118*S)
    # mock AI answer card
    cw=W-2*M; ch=int(330*S); d.rounded_rectangle((M,y,M+cw,y+ch),radius=int(18*S),fill=PANEL,outline=LINE,width=2)
    px=M+int(30*S); py=y+int(26*S)
    d.text((px,py),'You asked',font=f('Inter-Medium',17*S),fill=MUTED)
    d.text((px,py+int(28*S)),'“Who’s the best plumber near me?”',font=f('Inter-SemiBold',27*S),fill=CREAM)
    py+=int(84*S); d.line((px,py,M+cw-int(30*S),py),fill=LINE,width=1); py+=int(18*S)
    rows=[('1.','A competitor','recommended'),('2.','Another competitor','recommended'),('3.','A third competitor','recommended')]
    for n,a,b in rows:
        d.text((px,py),n+'  '+a,font=f('Inter-Regular',24*S),fill=CREAM); d.text((M+cw-int(30*S),py),b,font=f('Inter-Regular',20*S),fill=MUTED,anchor='ra'); py+=int(40*S)
    d.text((px,py+int(6*S)),'Your business',font=f('Inter-SemiBold',24*S),fill=RED); d.text((M+cw-int(30*S),py+int(8*S)),'not mentioned',font=f('Inter-SemiBold',20*S),fill=RED,anchor='ra')
    y+=ch+int(40*S)
    para='We ask an AI model the question your customers ask, check your website the way AI reads it, and give you a score in about a minute.'
    for l in wrap(d,para,f('Inter-Regular',25*S),cw): d.text((M,y),l,font=f('Inter-Regular',25*S),fill=MUTED); y+=int(37*S)
    y+=int(26*S)
    items=[('01','Named or not','Does the AI recommend you, by name?'),('02','12 site checks','AI crawlers, schema, FAQ, llms.txt and more'),('03','Your score','Out of 100, with what to fix first')]
    for n,t,s in items:
        d.line((M,y,W-M,y),fill=LINE,width=1)
        d.text((M,y+int(20*S)),n,font=f('Inter-SemiBold',18*S),fill=RED)
        d.text((M+int(60*S),y+int(14*S)),t,font=f('InterDisplay-Bold',27*S),fill=CREAM)
        d.text((W-M,y+int(20*S)),s,font=f('Inter-Regular',19*S),fill=MUTED,anchor='ra'); y+=int(66*S)
    d.line((M,y,W-M,y),fill=LINE,width=1); y+=int(34*S)
    qp=int(170*S); d.rounded_rectangle((M,y,M+qp+20,y+qp+20),radius=10,fill=(255,255,255)); im.paste(qr(qp),(M+10,y+10))
    x=M+qp+int(50*S); cy=y+(qp+20)/2
    d.text((x,cy-int(56*S)),'Scan for your free audit',font=f('InterDisplay-Bold',34*S),fill=CREAM,anchor='lm')
    d.text((x,cy-int(10*S)),'Takes about a minute. No card.',font=f('Inter-Medium',22*S),fill=RED,anchor='lm')
    d.text((x,cy+int(30*S)),'AEO by HSW365 Media from $997/mo',font=f('Inter-Regular',20*S),fill=MUTED,anchor='lm')
    d.text((x,cy+int(60*S)),'Full AEO audit $1,497',font=f('Inter-Regular',20*S),fill=MUTED,anchor='lm')
    y+=qp+20
    d.text((W/2,min(H-int(30*S) if H<1500 else y+int(70*S),H-30)),'Example answer shown. AI answers change by model and moment.',font=f('Inter-Regular',15*S),fill=(110,106,100),anchor='mm')
    print(out,'content ends',y,'of',H)
    im.save(out,optimize=True); return y
if __name__=='__main__':
    o=sys.argv[1]
    build(1080,1350,64,44,0.86,o+'/aeo-feed.png')
    build(1080,1920,76,190,1.0,o+'/aeo-story.png')
