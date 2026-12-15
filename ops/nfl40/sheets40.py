"""Two reproducible, one-page Week 15 private staging sheets."""
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal,ROUND_HALF_UP

ET=ZoneInfo('America/New_York')
NAVY='#102C42'
TEAL='#07675F'
GREY='#40576A'
MINT='#C2F4DE'
GOLD='#FFE083'
INK='#112F40'
WHITE='#FFFFFF'
def local(g):
    return datetime.fromisoformat(g['date']).astimezone(ET)

def short(team):
    return team.split()[-1]

def render(c,pin):
    games=sorted(c['games'],key=local)
    preview=c['status']=='preview'
    status='TUESDAY PREVIEW   /   NOT FROZEN' if preview else 'WEDNESDAY STAGING   /   PRIVATE'
    title='Preview' if preview else 'Staging'
    stamp=datetime.fromisoformat(c['generated']).astimezone(ET).strftime('%b %d, %Y  •  %I:%M %p ET')
    files={}
    for pool in (False,True):
        W,H=(612,792) if pool else (792,612)
        pdf=BytesIO()
        page=Canvas(pdf,pagesize=(W,H),invariant=1)
        heading='KILLA B   /   Model B pool draft' if pool else 'NFL Week 15   /   Four-model picks'
        page.setTitle(heading+' - '+title)
        def rect(x,y,w,h,col):
            page.setFillColor(HexColor(col))
            page.rect(x,y,w,h,fill=1,stroke=0)
        def txt(x,y,s,n=10,b=False,col=INK,right=False):
            page.setFont('Helvetica-Bold' if b else 'Helvetica',n)
            page.setFillColor(HexColor(col))
            (page.drawRightString if right else page.drawString)(x,y,s)
        rect(0,H-79,W,79,NAVY)
        txt(25,H-21,'FORECASTEDGE     /     2026     /     WEEK 15',9,True,MINT)
        txt(W-25,H-21,status,9,True,GOLD,True)
        txt(25,H-54,heading,21,True,WHITE)
        txt(W-25,H-51,'NO BET    /    16 GAMES',10,True,WHITE,True)
        txt(25,H-96,stamp,9,True,GREY)
        txt(W-25,H-96,'Yellow marks the suggested winner' if pool else 'Scores in away–home order    /    T = projected total    /    Gold = split pick',9,False,GREY,True)
        y=H-123
        rect(24,y,W-48,19,TEAL)
        txt(31,y+6,'KICKOFF  /  ET',8,True,WHITE)
        if pool:
            txt(140,y+6,'AWAY',9,True,WHITE)
            txt(369,y+6,'HOME',9,True,WHITE)
        else:
            txt(123,y+6,'AWAY  @  HOME',8,True,WHITE)
            for i,s in enumerate(('MODEL A','MODEL B','MODEL C','C-QB')):
                txt(283+122*i,y+6,s,8,True,WHITE)
        step=32 if pool else 26
        splits=0
        for j,g in enumerate(games):
            y-=step
            rect(24,y,W-48,step-0.6,'#F0F5F7' if j%2==0 else '#FAFBFC')
            ko=local(g)
            txt(31,y+step/2+1,ko.strftime('%a  %b %d'),9,True)
            txt(31,y+step/2-9,ko.strftime('%I:%M %p').lstrip('0'),8.5,False,GREY)
            if pool:
                for x,side in [(132,'away'),(361,'home')]:
                    picked=g['models']['B']['winner']==g[side]
                    if picked:
                        rect(x,y+4,217,24,GOLD)
                    page.setStrokeColor(HexColor(NAVY))
                    page.rect(x+7,y+11,10,10)
                    if picked:
                        page.setLineWidth(1.6)
                        page.line(x+8,y+16,x+11,y+13)
                        page.line(x+11,y+13,x+17,y+20)
                        page.setLineWidth(1)
                    txt(x+24,y+12,g[side],10.4,picked)
            else:
                split=len({p['winner'] for p in g['models'].values()})>1
                if split:
                    splits+=1
                    rect(115,y+1,158,step-2,GOLD)
                txt(123,y+9,short(g['away'])+' @ '+short(g['home']),10,True)
                for i,m in enumerate(('A','B','C','C-QB')):
                    p=g['models'][m]
                    x=283+i*122
                    a,h=p['projectedAway'],p['projectedHome']
                    txt(x,y+15,short(p['winner']),10,True,TEAL)
                    txt(x,y+4.5,f'{a:.1f} – {h:.1f}    T {a+h:.1f}',8.6,False,GREY)
        if pool:
            mn=[g for g in games if local(g).weekday()==0]
            if len(mn)==1:
                g=mn[0]
                p=g['models']['B']
                a,h=[Decimal(str(p[k])) for k in ('projectedAway','projectedHome')]
                rect(24,y-61,W-48,50,NAVY)
                txt(35,y-29,'MONDAY NIGHT   /   MODEL B TIEBREAKER',9,True,MINT)
                txt(35,y-49,f"{short(g['away'])} {a}   •   {short(g['home'])} {h}   •   Total {a+h}",12,True,WHITE)
                txt(W-37,y-44,'Rounded   '+str((a+h).quantize(Decimal('1'),rounding=ROUND_HALF_UP)),15,True,GOLD,True)
            txt(25,65,'Review only. No pool entry was submitted or changed. Existing overrides remain separate.',9,True)
            txt(25,49,'Experimental scores. No verified QB or injury adjustments. All times Eastern.',9,False,GREY)
        else:
            txt(25,54,f'{splits} split matchups   /   64 projections   /   208 completed games   /   All selections NO BET',10,True,TEAL)
            txt(25,39,'Experimental scores. Confidence, sportsbook lines, spread and O/U picks unavailable. QB and injury adjustments unverified.',9,False,GREY)
        txt(25,18,'PRIVATE STAGING     /     '+pin[:16],8,True,GREY)
        txt(W-25,18,'No official freeze or grading',8,True,GREY,True)
        page.showPage()
        page.save()
        files[('KILLA-B' if pool else 'NFL-Four-Models')+'-Week15-'+title+'.pdf']=pdf.getvalue()
    return files
