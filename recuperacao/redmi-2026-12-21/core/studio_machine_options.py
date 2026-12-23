"""Machine of Cuts: bounded user preferences and pause-aware duration targets."""
import hashlib, json, math
from statistics import median
PROFILES={'auto':None,'short':(30.,60.),'medium':(60.,120.),'long':(120.,180.)}
LOOKS={'natural':'','vivid':'eq=contrast=1.06:saturation=1.18:brightness=0.01','cinema':'eq=contrast=1.09:saturation=0.86:gamma=0.98','bw':'hue=s=0'}
DEFAULT={'duration':'auto','count':3,'framing':'smart','effect':'natural','fade':False}
def normalize(raw=None):
    if raw is None:raw={}
    if not isinstance(raw,dict):raise ValueError('Ajustes de corte inválidos.')
    o=dict(DEFAULT)
    for key,allowed in [('duration',PROFILES),('framing',('smart','full','fill')),('effect',LOOKS)]:
        v=raw.get(key,o[key])
        if not isinstance(v,str) or v not in allowed:raise ValueError('Ajuste inválido: '+key)
        o[key]=v
    count=raw.get('count',o['count'])
    if isinstance(count,str) and count in ('1','2','3','4','5'):count=int(count)
    if type(count) is not int or not 1<=count<=5:raise ValueError('Escolha de 1 a 5 cortes.')
    o['count']=count
    f=raw.get('fade',False)
    if f in ('1','0'):f=f=='1'
    if type(f) is not bool:raise ValueError('Transição inválida.')
    o['fade']=f
    return o
def recipe(o):
    return hashlib.sha256(json.dumps(normalize(o),sort_keys=True,separators=(',',':')).encode()).hexdigest()[:12]
def pause_points(audio,rate=8000):
    """Centres of pauses >=0.5s, not peak-volume cut points."""
    step=rate//4;quiet=[]
    for p in range(0,len(audio)-step+1,step):
        a=audio[p:p+step]
        rms=math.sqrt(sum(v*v for v in a)/len(a))
        quiet.append(rms<=412) # approximately -38 dBFS
    out=[];i=0
    while i<len(quiet):
        if not quiet[i]:i+=1;continue
        j=i+1
        while j<len(quiet) and quiet[j]:j+=1
        if j-i>=2:out.append((i+j)/8.)
        i=j
    return out
def pick_edge(p,pauses,lo,hi,window):
    eligible=[t for t in pauses if lo<=t<=hi and abs(t-p)<=window]
    return min(eligible,key=lambda t:abs(t-p)) if eligible else None
def refine(a,b,anchor,total,pauses,profile):
    a,b=max(0.,a),min(total,b)
    original=(a,b)
    target=PROFILES[profile]
    if target and b-a>target[1]:
        # Only shorten to the requested target if both proposed boundaries
        # fall in pauses (or original boundaries). Otherwise keep context.
        length=(target[0]+target[1])/2
        x=max(a,min(b-length,anchor-length*.42));y=x+length
        xx=a if abs(a-x)<.3 else pick_edge(x,pauses,a,anchor-3.,8.)
        yy=b if abs(b-y)<.3 else pick_edge(y,pauses,anchor+3.,b,8.)
        if xx is not None and yy is not None and xx<anchor<yy and yy-xx>=10:
            a,b=xx,yy
    # Small boundary adjustments preserve the chosen anchor and avoid
    # mid-word cut when a genuine quiet moment is close by.
    x=pick_edge(a,pauses,max(0.,a-3.),min(anchor-1.,a+2.),3.)
    y=pick_edge(b,pauses,max(anchor+1.,b-2.),min(total,b+3.),3.)
    aa=a if x is None else x;bb=b if y is None else y
    if bb-aa>=9.8:a,b=aa,bb
    if b-a<9.8:return original
    return (round(a,3),round(b,3))
