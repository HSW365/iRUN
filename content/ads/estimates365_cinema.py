"""Estimates365 draft ad — use iRUN's existing Cinema renderer with licensed motion clips.
No external generation APIs, no posting, no payment. Pexels clips are illustrative licensed B-roll,
not testimonials or demonstrations of the actual application.
"""
import json, os, sys, subprocess
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFont
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'engine'))
os.environ['IRUN_MOVIE_FREE']='1'
os.environ['IRUN_CINEMA_QUALITY']='1'
os.environ['IRUN_NARRATOR']='kokoro'
os.environ['IRUN_NARRATOR_BLEND']='am_michael'
os.environ['IRUN_NARRATOR_SPEED']='1.02'
for name in ('ELEVENLABS_API_KEY','POLLINATIONS_TOKEN','POLLINATIONS_KEY'):
    os.environ.pop(name,None)
import movie, narrator, cinema_quality as CQ, qr
movie.set_aspect("9:16")
W,H=1080,1920
work=Path('work/estimates365-live-action'); work.mkdir(parents=True,exist_ok=True)
out=Path('out/estimates365-cinema'); out.mkdir(parents=True,exist_ok=True)
scenes=[
    (9618043,'Ron Lach','Plans after hours','CONTRACTORS,','STILL WRITING ESTIMATES AT NIGHT?','Contractors, are estimates and proposals eating up your time?'),
    (8471050,'Thirdman','Team reviewing plans','MEET','ESTIMATES365','Meet Estimates three six five. AI-powered estimating software built for contractors.'),
    (6474358,'Tima Miroshnichenko','Construction professional checking plans','ESTIMATE.','TAKE OFF. PROPOSE.','Build detailed estimates, organize takeoffs, and prepare professional proposals.'),
    (35168473,'Harrun Muhammad','Construction team reviewing plans on site','GET YOUR','BIDS OUT FASTER.','Spend less time on paperwork and get your bids out faster.'),
]
cta='Explore Estimates three six five at H S W three six five dot net.'
link='https://hsw365.net/products/ai-estimate-software-contractors'
def run(*a):
    subprocess.run(list(map(str,a)),check=True)
def ff(*a):
    run('ffmpeg','-hide_banner','-loglevel','error','-y',*a)
def font(size,name='BarlowCondensed-ExtraBold.ttf'):
    return ImageFont.truetype(str(ROOT/'assets/fonts'/name),size)
def overlay(path,head,body):
    im=Image.new('RGBA',(W,H));d=ImageDraw.Draw(im)
    # unobtrusive brand and crisp high-contrast typography over actual footage.
    d.rounded_rectangle((56,110,374,187), radius=13,fill=(5,10,15,198))
    d.text((76,120),'ESTIMATES365',font=font(48),fill=(240,249,250,255))
    for y in range(1080,H):
        a=round(175*min(1,(y-1080)/420))
        d.line((0,y,W,y),fill=(4,10,19,a))
    d.rectangle((62,1284,205,1291),fill=(34,211,238,255))
    d.text((62,1320),head,font=font(72),fill=(34,211,238,255))
    f=font(94)
    while d.textlength(body,font=f)>W-124:
        f=font(f.size-3)
    d.text((62,1408),body,font=f,fill=(245,250,255,255),stroke_width=1,stroke_fill=(0,0,0,255))
    d.text((62,1550),'HSW365.NET',font=font(38,'SpaceMono-Bold.ttf'),fill=(225,239,242,255))
    im.save(path)
# Only use the verified official Pexels free-download endpoints. Stop on denial or invalid media.
def source(vid):
    dst=work/f'{vid}.mp4'
    with requests.get(f'https://www.pexels.com/download/video/{vid}/',stream=True,timeout=(25,180)) as r:
        r.raise_for_status()
        if 'text/html' in r.headers.get('content-type',''):
            raise RuntimeError('Footage download did not return a video')
        with dst.open('wb') as f:
            for chunk in r.iter_content(1024*1024): f.write(chunk)
    return dst
voice=work/'voice';voice.mkdir(exist_ok=True)
narrator.main(str(voice),[s[5] for s in scenes]+[cta])
parts=[]
credits=[]
for i,(vid,author,desc,head,body,say) in enumerate(scenes,1):
    clip=source(vid)
    audio=voice/f'vo{i}.wav'
    dur=max(5.5,movie.audio_dur(str(audio))+.85)
    CQ.inspect_clip(str(clip),dur)
    mask=work/f'overlay-{i}.png';overlay(mask,head,body)
    part=work/f'shot-{i}.mp4'
    movie.render_shot(str(clip),str(part),dur,'street',[(str(mask),-.1,dur+.3)],audio=str(audio))
    CQ.inspect_clip(str(part),dur-.1,audio=True)
    parts.append(part)
    credits.append(dict(source=f'https://www.pexels.com/video/{vid}/',creator=author,description=desc))
# A graphic end card is separate from the live-action body; held long enough to read and scan.
card=Image.new('RGB',(W,H),(5,11,19));d=ImageDraw.Draw(card)
logo=ROOT/'assets/brand/hsw365media-logo.jpg'
if logo.exists():
    lg=Image.open(logo).convert('RGB');lg.thumbnail((250,200));card.paste(lg,((W-lg.width)//2,260))
def center(y,txt,size,color,name='BarlowCondensed-ExtraBold.ttf'):
    f=font(size,name)
    while d.textlength(txt,font=f)>W-100: f=font(f.size-2,name)
    d.text(((W-d.textlength(txt,font=f))/2,y),txt,font=f,fill=color)
center(600,'ESTIMATES365',158,(235,245,249))
d.rectangle((300,790,780,798),fill=(34,211,238))
center(850,'ESTIMATE. PROPOSE. BID.',74,(34,211,238))
center(1010,'HSW365.NET',84,(245,250,255))
q=qr.card(link,size=340,label='SCAN TO EXPLORE')
card.paste(q,((W-q.width)//2,1160),q if q.mode=='RGBA' else None)
center(1700,'HSW365 MEDIA',47,(152,177,187),'SpaceMono-Bold.ttf')
cardfile=work/'card.png';card.save(cardfile)
part=work/'end.mp4';duration=max(4.5,movie.audio_dur(str(voice/'vo5.wav'))+.8)
movie.render_shot(str(cardfile),str(part),duration,'healing',[],still=True,audio=str(voice/'vo5.wav'))
parts.append(part)
concat=work/'concat.txt';concat.write_text(''.join("file '"+str(p.resolve())+"'\n" for p in parts))
cut=work/'cut.mp4';ff('-f','concat','-safe','0','-i',concat,'-c','copy',cut)
total=movie.probe_dur(str(cut))
score=work/'score.wav';movie.free_score(total+1,str(score),seed=365)
final=out/'ESTIMATES365-draft.mp4'
# Generated-in-house score, ducked under natural voice. No paid audio API.
ff('-i',cut,'-i',score,'-filter_complex','[0:a]asplit=2[vo][key];[1:a]volume=0.24[bed];[bed][key]sidechaincompress=threshold=0.025:ratio=8[duck];[vo][duck]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1: LRA=8[mix]'.replace('TP=-1: LRA','TP=-1:LRA'),'-map','0:v','-map','[mix]','-c:v','copy','-c:a','aac','-b:a','192k','-t',str(total),'-movflags','+faststart',final)
quality=CQ.inspect_clip(str(final),total-.1,audio=True,motion=False)
ff('-ss','1.5','-i',final,'-frames:v','1',out/'poster.jpg')
(out/'review.json').write_text(json.dumps(dict(status='draft-rendered-awaiting-human-review',duration=total,quality=quality,sources=credits,license='https://www.pexels.com/legal-pages/license/',motion='licensed stock footage; no generated stills',publish=False),indent=2))
print('DRAFT_RENDER_COMPLETE',total)
