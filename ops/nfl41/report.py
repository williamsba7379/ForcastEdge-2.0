"""Private printable Week 15 research view."""
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import simpleSplit
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import csv,json,sys
def winner(g,s):return g['teams'][int(s[1]>s[0])]
def pair(s):return f'{s[0]:.1f} – {s[1]:.1f}'
def total(s):return f'{sum(s):.1f}'
def flip(g,m):return m!='E' and winner(g,g['enhanced'][m])!=winner(g,g['original'][m])
def factors(g,m):
    if m=='E':return 'Prior-error weighted blend of enhanced A, B, C and C-QB'
    d=g['terms'][m]
    return ' | '.join(f'{team} '+', '.join(f'{k} {v:+.3f}' for k,v in side.items()) for team,side in zip(g['teams'],d))
def report(data,root):
    root.mkdir(exist_ok=True)
    games=data['results']
    def local(t):return datetime.fromisoformat(t).astimezone(ZoneInfo('America/New_York'))
    label=local(data['asOf']).strftime('%b %d, %Y    %I:%M %p ET')
    with (root/'NFL41-Comparison.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow(['Event','Kickoff ET','Away','Home','Model','Original winner','Old away','Old home','Old total','New winner','New away','New home','New total','Change in total','Winner change','Factors in points before rounding','Venue','Roof','Wind mph / peak gust mph / temp F / precip mm / snow cm','Counted or conditional','Watch only','Policy'])
        for g in games:
            for m,s in g['enhanced'].items():
                o=g['original'].get(m)
                w.writerow([g['id'],str(local(g['kickoff'])),*g['teams'],m,
                    *([winner(g,o),*o,total(o)] if o else ['']*4),winner(g,s),*s,total(s),
                    round(sum(s)-sum(o),1) if o else '',('YES' if flip(g,m) else 'No') if o else 'New',factors(g,m),
                    g['venue'],g['roof'],str(g['weather'] or 'N/A'),'; '.join(g['notes']),'; '.join(g['watch']),'NO BET'])
    p=Canvas(str(root/'NFL41-Week15.pdf'),pagesize=(612,792),invariant=1)
    p.setTitle('ForecastEdge NFL 4.1 | Week 15 comparisons')
    navy='#132D43';ink='#142F41';green='#076659';gold='#FFDF88';light='#EDF4F5';grey='#41596E';white='#FFFFFF'
    def rect(x,y,w,h,c):
        p.setFillColor(c);p.rect(x,y,w,h,stroke=0,fill=1)
    def text(x,y,s,n=10,b=False,c=ink,limit=550):
        font='Helvetica-Bold' if b else 'Helvetica'
        n=min(n,n*limit/max(1,p.stringWidth(s,font,n)))
        if n<7:print('small',round(n,1),s)
        p.setFillColor(c);p.setFont(font,n);p.drawString(x,y,s)
    def top(title,sub,page):
        rect(0,715,612,77,navy)
        text(25,769,'FORECASTEDGE    /    NFL 4.1     •     WEEK 15',10,1,'#AEE5D8')
        text(382,769,'RESEARCH ONLY    /    NO BET',10,1,gold)
        text(25,734,title,21,1,white)
        text(25,696,sub,9.8,False,grey,564)
        rect(25,39,562,1,'#C1D4DC')
        text(25,22,label+'    /    4.0 preview    /    No changes to frozen picks or KILLA B',8.6,False,grey)
        text(552,22,str(page)+' / 6',9,1)
    def band(y,items):
        rect(25,y-5,562,19,green)
        for x,v in items:text(x,y+1,v,8.5,1,white)
    top('What changed for Week 15?','Enhanced winners below. Gold marks a change from the same model’s 4.0 preview. E is new.',1)
    band(666,[(32,'KICKOFF  ET'),(140,'AWAY @ HOME'),*[(270+i*64,m) for i,m in enumerate(['A','B','C','C-QB','E'])]])
    for i,g in enumerate(games):
        y=645-23*i
        rect(25,y-6,562,22,light if i%2==0 else '#F8FAFB')
        text(32,y,local(g['kickoff']).strftime('%a %d   %I:%M %p'),9)
        text(140,y,' @ '.join(g['teams']),10,1)
        for j,(m,s) in enumerate(g['enhanced'].items()):
            x=270+j*64
            if flip(g,m):rect(x-5,y-5,50,20,gold)
            text(x,y,winner(g,s),10,True,green if m=='B' else ink)
    count=sum(flip(g,'B') for g in games)
    text(25,265,f'Model B changes ({count})   /   Scores in away–home order',14,1)
    y=241
    for g in games:
        if flip(g,'B') and y>=190:
            o=g['original']['B'];s=g['enhanced']['B']
            text(25,y,' @ '.join(g['teams'])+'     '+winner(g,o)+'   '+pair(o)+'     to     '+winner(g,s)+'   '+pair(s),11,1,green)
            text(25,y-16,factors(g,'B'),9.3)
            y-=44
    if count>2:text(25,153,"See the highlighted rows on pages 2–5 for remaining changes.",9)
    text(25,137,'How to read this comparison',13,1)
    for i,line in enumerate(['Scores are away first. Margin changes under one point are sensitive to small input errors.',
        'C-QB uses a conditional quarterback scenario only when evidence and sample size qualify.',
        'Pages 2–5 show every original and adjusted score. Page 6 gives the historical replay and limitations.',
        'The accompanying CSV lists each team’s point adjustments before rounding. No pool changes were made.']):
        text(25,116-i*16,line,10,False,grey,560)
    p.showPage()
    for page in range(4):
        top(f'Game comparison   /   {page*4+1:02d}–{page*4+4:02d}', 'Scores and point effects are away / home. D = disruption, OL = line loss, S = skill loss, DEF = opposing absences.',page+2)
        for i,g in enumerate(games[page*4:page*4+4]):
            y=669-i*160
            rect(25,y-5,562,20,navy)
            text(32,y+1,' @ '.join(g['teams'])+'    /    '+local(g['kickoff']).strftime('%a %d  %I:%M %p'),10.2,1,white)
            text(248,y+1,g['venue']+'  /  '+g['roof'],9.4,1,white,332)
            for x,s in zip([32,89,206,258,380,438],['MODEL','ORIGINAL','TOTAL','ENHANCED','TOTAL','PICK']):
                text(x,y-16,s,8,1,grey)
            for j,(m,s) in enumerate(g['enhanced'].items()):
                z=y-29-13*j
                o=g['original'].get(m)
                if flip(g,m) or j%2==0:rect(25,z-3,562,12.8,gold if flip(g,m) else light)
                for x,v in zip([32,89,206,258,380,438],[m,pair(o) if o else 'New blend',total(o) if o else '-',pair(s),total(s),(winner(g,o)+' to ' if flip(g,m) else '')+winner(g,s)]):
                    text(x,z,v,9.4,x in (32,258,438),green if x==438 else ink)
            f=g['weather']
            note=f'{f[2]:.0f} F, wind {f[0]:.1f} mph, gust {f[1]:.0f}, precip {f[3]:g} mm, snow {f[4]:g} cm' if f else 'Outdoor forecast excluded'
            text(31,y-95,note+f"   /   Weather total {g['weatherTotal']:+.2f} pts".replace('-0.00','0.00'),9,True,green)
            effects=[]
            for k,name in [('disruption','D'),('OL','OL'),('skill','S'),('defensive absences','DEF'),('matchup','C matchup'),('QB scenario','QB')]:
                a,h=[side.get(k,0) for side in g['terms']['C-QB']]
                if a or h:effects.append(f'{name} {a:+.2f}/{h:+.2f}')
            text(31,y-108,'    '.join(effects),9.1,False,ink,550)
            text(31,y-121,'Counted: '+('; '.join(g['notes']) or 'No verified personnel adjustment'),9,False,grey,550)
            text(31,y-134,'Watch only: '+('; '.join(g['watch']) or 'No additional QB or line flags in matched feed'),9,False,grey,550)
        p.showPage()
    top('What the backtest supports','Weeks 5–14 of 2026   /   144 games   /   143 decisions and one tie   /   Lower average error is better.',6)
    band(665,[(32,'MODEL'),(180,'WIN–LOSS'),(301,'TEAM ERROR'),(448,'TOTAL ERROR')])
    for i,(k,r) in enumerate(data['historical'].items()):
        y=641-i*22
        if i%2==0:rect(25,y-5,562,21,light)
        for x,v in zip([32,180,301,448],[k if k.startswith('base') else 'Enhanced '+k,f"{r['wins']}–{r['decisions']-r['wins']}",str(r['scoreMAE']),str(r['totalMAE'])]):
            text(x,y,v,10,True)
    y=425
    for h,body in [
        ('Walk-forward replay, not official grading','Each week uses prior games only. We recomputed baseline projections using the existing scoring formulas. The historical test includes defensive disruption and the C matchup adjustment. It excludes weather, availability and injury effects because Wednesday snapshots were unavailable. No historical C-QB advantage can be inferred.'),
        ('What Model E learned','Each component receives inverse prior team-score error weight with eight games of shrinkage. Week 15 weights: '+', '.join(f'{k} {100*v:.2f}%' for k,v in data['weights'].items())+'. C and C-QB overlap. E is experimental and does not represent four independent votes.'),
        ('What changes the scores','A and B include opponent disruption, weather and absences. C and C-QB also move 22% toward the offense versus defense scoring estimate. C-QB adds a conditional passer adjustment. The coefficients are hypotheses. Model B winner accuracy did not improve in the historical test.'),
        ('Evidence and uncertainty','ESPN and nflverse supply schedule, results and player data. Research injury penalties require matching ESPN injured reserve and NFL reserve transactions plus recent snaps. A questionable or prior-game out designation alone changes no points. A projected passer is not an official starter.'),
        ('Forecast handling','Open-Meteo hourly forecasts near each venue use three hours around play. Fixed roofs exclude outdoor weather, canopies attenuate it and unknown retractable roofs get no adjustment. Recheck conditions and lineups before kickoff. No projected total is a sportsbook line.')]:
        text(25,y,h,12,1,green);y-=15
        for line in simpleSplit(body,'Helvetica',10,556):
            text(25,y,line,10);y-=12
        y-=16
    print('bottom',y)
    p.showPage();p.save()
if __name__=='__main__':report(json.loads(Path(sys.argv[1]).read_text()),Path(sys.argv[2]))
