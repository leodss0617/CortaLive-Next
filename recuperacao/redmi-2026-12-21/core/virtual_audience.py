"""Público Virtual: deterministic, uncalibrated attention index, never a publication policy."""
import math,re
VERSION='audience-simulation-v1'
PROFILES=(('Gameplay',(0.40,0.15,0.30,0.15)),('Reação',(0.30,0.20,0.25,0.25)),('Conversas',(0.55,0.15,0.10,0.20)),('Curiosos',(0.35,0.20,0.15,0.30)),('Impacientes',(0.35,0.25,0.25,0.15)))
def num(x):return type(x) in (int,float) and math.isfinite(x)
def bounded(x):return max(0.,min(1.,x))
def score_signals(s):
    # Five viewing styles with 20 sensitivity levels apiece. No random or real viewers.
    vals=[]
    for name,w in PROFILES:
        p=[]
        for i in range(20):
            weighted=sum(a*b for a,b in zip(s,w))
            p.append(bounded((weighted-(i-9.5)*.018)*1.12))
        vals.append({'name':name,'viewers':20,'score':round(100*sum(p)/20)})
    return round(sum(v['score'] for v in vals)/len(vals)),vals
def validated_lines(lines,d):
    out=[]
    for x in lines[:300]:
        if not isinstance(x,(tuple,list)) or len(x)!=3:continue
        a,b,t=x
        if num(a) and num(b) and 0<=a<b<=d+.2 and isinstance(t,str) and t.strip():
            out.append((float(a),min(float(b),d),t.strip()[:250]))
    return sorted(out)
def validated_frames(frames,d):
    return sorted((float(t),float(m),float(s),float(c)) for row in frames[:64] if isinstance(row,(list,tuple)) and len(row)==4 for t,m,s,c in [row] if all(num(v) for v in row) and 0<=t<d and all(0<=v<=1 for v in (m,s,c)))
def coverage(lines,a,b):
    intervals=sorted((max(a,x),min(b,y)) for x,y,_ in lines if x<b and y>a)
    end=a; total=0.
    for x,y in intervals:
        total+=max(0.,y-max(x,end));end=max(y,end)
    return total/max(b-a,.01)
def signals(lines,frames,a,b):
    scoped=[f for f in frames if a<=f[0]<b]
    speech=[(x,y,t) for x,y,t in lines if x<b and y>a]
    if not scoped or not speech:return None
    cov=coverage(speech,a,b)
    words=' '.join(t for _,_,t in speech)
    # Audio transcription presence is not silence detection. Weak lexical features only.
    diversity=len(set(re.findall(r'\w+',words.casefold())))/max(1,len(re.findall(r'\w+',words.casefold())))
    hook=bool(re.search(r'\?|!|\b\d+\b|\b(?:olha|sabia|resultado|consegui|descobri|desafio|imagina|por que)\b',words,re.I))
    dangling=bool(re.match(r'^\s*(?:e aí|e ai|mas então|então|por isso|como eu falei|isso aí|aí|ai)\b',words,re.I))
    clarity=sum(bounded((s-.015)/.17)*(0.15 if m<.045 or m>.96 else 1) for _,m,s,_ in scoped)/len(scoped)
    movement=sum(bounded(ch/.14) for _,_,_,ch in scoped)/len(scoped)
    content=bounded(.26+.48*diversity+(.18 if hook else 0)-(.22 if dangling and a==0 else 0))
    speech_s=bounded(cov/.7)
    return (speech_s,clarity,.30+.70*movement,content)
def evaluate(duration,lines,frames):
    result={'version':VERSION,'state':'INSUFFICIENT','score':None,'hook_score':None,'viewers':100,'profiles':[],'timeline':[],'suggestions':[],'evidence':{'speech_lines':0,'frames':0},'method':'HEURISTIC_UNCALIBRATED'}
    if not num(duration) or not 0<duration<=480.5:return result
    d=float(duration); lines=validated_lines(lines,d);frames=validated_frames(frames,d)
    result['evidence']={'speech_lines':len(lines),'frames':len(frames)}
    if not lines or len(frames)<3:
        result['suggestions']=['Amostras de imagem ou fala com tempo insuficientes. Nenhuma nota estimada.'];return result
    hook=signals(lines,frames,0,min(d,3))
    if hook:result['hook_score']=score_signals(hook)[0]
    span=min(30.,max(10.,d/12))
    start=0.; segments=[]
    while start<d:
        end=min(start+span,d)
        sig=signals(lines,frames,start,end)
        if sig:
            score,_=score_signals(sig)
            reasons=[]
            if sig[0]<.45:reasons.append('pouca fala transcrita')
            if sig[1]<.40:reasons.append('imagem pouco legível nas amostras')
            if sig[2]<.45:reasons.append('pouca variação visual amostrada')
            if sig[3]<.50:reasons.append('poucos sinais textuais de contexto')
            segments.append((start,end,sig,score,'; '.join(reasons) or 'sinais de interesse presentes'))
        start=end
    if not segments:return result
    covered=sum(b-a for a,b,*_ in segments)/d
    result['evidence']['window_coverage']=round(covered,3)
    result['timeline']=[{'start':round(a,2),'end':round(b,2),'score':n,'reason':why} for a,b,sig,n,why in segments]
    if covered<.35:
        result['suggestions']=['Poucos intervalos com imagem e fala sincronizadas.'];return result
    s=tuple(sum((b-a)*sig[i] for a,b,sig,*_ in segments)/max(.01,covered*d) for i in range(4))
    if hook:s=tuple(.65*v+.35*h for v,h in zip(s,hook))
    result['score'],result['profiles']=score_signals(s)
    result['state']='ESTIMATED' if hook and covered>=.70 else 'PARTIAL'
    suggestions=[]
    if hook is None:suggestions.append('Gancho de 0–3s sem evidência de fala: conferir abertura; não presumir silêncio.')
    elif result['hook_score']<65:suggestions.append('Revisar os 3 primeiros segundos: uma abertura mais clara pode ajudar.')
    # Candidates are a diagnostic, not instructions to truncate the original story.
    risks=sorted(result['timeline'],key=lambda x:x['score'])[:3]
    for x in risks:
        if x['score']<70:suggestions.append(f"Rever {x['start']:.0f}–{x['end']:.0f}s: {x['reason']}.")
    if not suggestions:suggestions=['Amostras sem alerta forte; confira começo e desfecho antes de editar.']
    result['suggestions']=suggestions[:4]
    return result
def validate_report(r,ident,digest,duration):
    try:
        if not isinstance(r,dict) or r.get('version')!=VERSION or r.get('method')!='HEURISTIC_UNCALIBRATED':return False
        if not re.fullmatch('[a-f0-9]{32}',ident) or not re.fullmatch('[a-f0-9]{64}',digest):return False
        if r.get('clip_id')!=ident or r.get('sha256')!=digest or not num(r.get('duration')) or not num(duration) or abs(r['duration']-duration)>.5:return False
        if r.get('viewers')!=100 or r.get('state') not in ('INSUFFICIENT','PARTIAL','ESTIMATED'):return False
        for k in ('score','hook_score'):
            n=r.get(k)
            if n is not None and (type(n)!=int or not 0<=n<=100):return False
        if (r.get('score') is None)!=(r['state']=='INSUFFICIENT'):return False
        if not isinstance(r.get('suggestions'),list) or len(r['suggestions'])>4 or any(not isinstance(x,str) or len(x)>180 for x in r['suggestions']):return False
        if not isinstance(r.get('timeline'),list) or len(r['timeline'])>20:return False
        if any(not isinstance(t,dict) or not num(t.get('start')) or not num(t.get('end')) or not 0<=t['start']<t['end']<=duration+.5 or type(t.get('score'))!=int or not 0<=t['score']<=100 or not isinstance(t.get('reason'),str) or len(t['reason'])>180 for t in r['timeline']):return False
        return True
    except (TypeError,ValueError,KeyError):return False

def apply_framing(result,report):
    """Reuse the existing camera-review evidence only for the same exact MP4."""
    if not isinstance(report,dict) or report.get('id')!=result.get('clip_id') or report.get('sha256')!=result.get('sha256'):return False
    n=report.get('final_narrow')
    if type(n)!=int or not 0<=n<=6:return False
    result['evidence']['narrow_samples']=n
    if n and result.get('score') is not None:
        penalty=5*n
        result['score']=max(0,result['score']-penalty)
        for profile in result['profiles']:profile['score']=max(0,profile['score']-penalty)
        msg=f'Rever enquadramento: {n} amostra(s) estreita(s) detectada(s) pelo agente visual.'
        result['suggestions']=([msg]+result['suggestions'])[:4]
    return True
