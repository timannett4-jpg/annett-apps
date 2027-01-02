#!/usr/bin/env python3
"""Light tidy for a family photo. Never crops, never removes anything, never redraws.
Fixes exposure, flat contrast, mild colour casts, slightly dull colour, and adds a little crispness.
Keeps the EXIF (date taken, location) and the colour profile. Writes a JPEG.
Usage: tidy_photo.py <in> <out>   -> prints one JSON line with what it did, and when the photo was taken.
       tidy_photo.py --date <in>  -> prints only when it was taken (nothing is written).
"taken" is the camera's own date and time. "folder" is the trip day it belongs to ("Day 04"), counting
anything before 4am as the night before; null when the photo carries no date or falls outside the trip."""
import sys, json, io, datetime
import numpy as np
from PIL import Image, ImageOps, ImageFilter
try:
    import pillow_heif; pillow_heif.register_heif_opener()
except Exception: pass

def luma(a): return a[...,0]*0.2126+a[...,1]*0.7152+a[...,2]*0.0722

def sharpness(img):
    """Variance of a Laplacian on a small grey copy: low means soft or out of focus."""
    g=np.asarray(img.convert('L').resize((min(img.width,1200), max(1,int(img.height*min(img.width,1200)/img.width)))),dtype=np.float32)
    lap=(-4*g[1:-1,1:-1]+g[:-2,1:-1]+g[2:,1:-1]+g[1:-1,:-2]+g[1:-1,2:])
    return float(lap.var())

TRIP_START=datetime.date(2026,12,29); TRIP_DAYS=46

def when(im):
    """Date taken from the photo itself: {'taken': 'YYYY-MM-DD HH:MM:SS' or None, 'folder': 'Day NN' or None}."""
    try:
        e=im.getexif().get_ifd(0x8769)
        raw=e.get(0x9003) or e.get(0x9004)
        t=datetime.datetime.strptime(str(raw).strip()[:19],'%Y:%m:%d %H:%M:%S')
    except Exception:
        return {'taken':None,'folder':None}
    n=((t-datetime.timedelta(hours=4)).date()-TRIP_START).days+1
    return {'taken':t.strftime('%Y-%m-%d %H:%M:%S'),'folder':('Day %02d'%n) if 1<=n<=TRIP_DAYS else None}

def tidy(src,dst):
    im=Image.open(src); exif=im.info.get('exif'); icc=im.info.get('icc_profile'); w=when(im)
    im=ImageOps.exif_transpose(im)            # turn it the right way up, and keep it that way
    exif=im.info.get('exif',exif)             # the same EXIF with the sideways flag cleared
    im=im.convert('RGB'); did=[]
    a=np.asarray(im,dtype=np.float32)/255.0
    small=a[::8,::8]; L=luma(small)
    lo,hi=np.percentile(L,[0.5,99.5]); med=float(np.median(L))
    night=float((L<0.12).mean())>0.50 and float(np.percentile(L,99.95))>0.80   # mostly black with real lights in it: fireworks, night streets
    # 1. Levels: stretch only when the photo does not use the range, and never by much.
    if not night:
        lo_use=lo*0.7 if 0.02<lo<=0.25 else 0.0   # leave true blacks alone
        hi_use=hi+(1-hi)*0.3 if hi<0.94 else 1.0
        if lo_use>0.01 or hi_use<0.99:
            a=np.clip((a-lo_use)/max(hi_use-lo_use,0.5),0,1); did.append('contrast')
    # 2. Exposure: a gentle curve toward a normal mid-tone. Night shots stay night shots.
        L=luma(a[::8,::8]); med=float(np.median(L)); p90=float(np.percentile(L,90)); g=1.0
        # Brighten only when even the bright parts are dull. A lit face against a dark room is left as it is.
        if med<0.30 and p90<0.62: g=max(0.76, np.log(0.5*(med+0.30))/np.log(max(med,1e-3)))
        elif med>0.68: g=min(1.25, np.log(0.5*(med+0.68))/np.log(med))
        if abs(g-1)>0.03:
            a=a**g; did.append('brighter' if g<1 else 'toned down')
    # 3. Colour cast: "shades of grey" estimate of the light, moved half way and never more than 6%.
        s=np.clip(a[::8,::8],1e-4,1).reshape(-1,3)
        ill=(s**6).mean(0)**(1/6); gains=ill[1]/ill
        if 0.80<gains.min() and gains.max()<1.25:          # wilder than that is the scene itself (sunset, stage lights)
            gains=np.clip(1+(gains-1)*0.5,0.94,1.06)
            if np.abs(gains-1).max()>0.015:
                a=np.clip(a*gains,0,1); did.append('colour cast')
    # 4. A touch more colour when it is flat.
        s=a[::8,::8]; sat=float((s.max(-1)-s.min(-1)).mean())
        if sat<0.20:
            Lf=luma(a)[...,None]; k=1.10 if sat<0.12 else 1.06
            a=np.clip(Lf+(a-Lf)*k,0,1); did.append('colour')
    out=Image.fromarray((a*255+0.5).astype(np.uint8),'RGB')
    # 5. Crispness: small and capped, so skin and skies do not go gritty.
    sh=sharpness(out)
    r=max(1.2,out.width/2400)
    out=out.filter(ImageFilter.UnsharpMask(radius=r,percent=70 if sh<400 else 45,threshold=3)); did.append('crisper')
    kw=dict(optimize=True)
    if exif: kw['exif']=exif
    if icc: kw['icc_profile']=icc
    import os
    for q,scale in ((90,1),(85,1),(80,1),(82,0.85),(80,0.7)):   # Drive takes at most about 7 MB a file from here
        o=out if scale==1 else out.resize((int(out.width*scale),int(out.height*scale)),Image.LANCZOS)
        o.save(dst,'JPEG',quality=q,**kw)
        if os.path.getsize(dst)<7_000_000: break
    out=o
    return {'w':out.width,'h':out.height,'bytes':os.path.getsize(dst),'did':did,'soft':sh<12,**w}

if __name__=='__main__':
    if sys.argv[1]=='--date': print(json.dumps(when(Image.open(sys.argv[2]))))
    else: print(json.dumps(tidy(sys.argv[1],sys.argv[2])))
