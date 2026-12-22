"""Fail-closed camera preset for the verified Luanz7 lineup graphic.

A preset is eligible only when all four independent graphic signatures match
throughout the sampled interval and the middle inset contains a live face.
Unknown graphics, mixed layouts, or missing evidence use the normal planner.
"""
from __future__ import annotations

import base64
import math
import subprocess
import zlib

_CORNERS=((0,0,.25,.119),(.75,0,1.,.117),(.003,.855,.23,.997),(.775,.857,.997,.998))
_CAMERA=(.331,.133,.343,.337)
_SIGNATURE='c-jq*NpBhl0ELfW@KR^N#>OU?Wnf@1`#KB^W;crs*nrJua4;BVn1S(N1~5xp+fj4rp{mrX>T+tUs)tso)F|qqd!t5ePF0nrhvtuz!_#|u(v!Z&Fbp$fM&rq7IOtOC;9;vplGtf^TA%kO*H@R9lhNRuD8r2wN#OP4UZ11~qw&>bGM<bFG`1CNw<(IK_j*mT!wj!!l4d5uE|xUZXu3m^eVlA`FZ!K9XF8*sjV$6jYo8HB|FB41_6C#dQJ3gYcr_c_q|V!IoQx;2o5|>`@qni534i49M1IOpRITU^macCeOgTF>XDpQ(<be!BHjg6?Pik~?eLbddJm*H7QNK1$6ZMK$zw2xEhuCp}%7z0$pC@EOaID%i0^1o!rg-ekHiC%LX4V?DNCB@A$|W?1$`y`mAb#Su*&POr+L$IA*qTTpT;JFbiSBIxplVaAGw6+GgWj~dyl%BQU>I>AZm&PM9f?N5Q$>l2A)HDk_V$wd=}ab_Ef(_m;!){n)TpPZdbL`s)@mom_iI>v8tWMT)kp7--=heEY>`c@hT$ZMV-1{WfBX8+r(g7Fy8nniV_I)rJo@mwi4!fl^Ulqi9}Jk$({~?!`uMZI{(belg<*J$_S+Md{>9+S@1H+={o?muKmYkjt8!8$+U5MAs(Uf~?Ylqze)ZqWm(PA6OX-8$X%j7{O_}~DFJAuh(>G7P?tT1rHW>*;k4}{e#Fk-x`SJ0S%XT*zA!D(C$L&hw)_791-nn3g!}e*x6F^*UmlJ_~yIKEsDC7_NLMUo?FRf@HNTWAHLa_wVnr(>J6Lh*!kCeZ<BGg!9@_Q0XX3Gi3A|}1e<%P|9joP1f>r4i7IA=204?-{`T9Sz+;&mwL1pv?!A6+)`K?iDAONBy(QY_t$Yh?g<QoXvm=(dZwlX$@9u<K-oxYeQnfO54rU?{p!Y32^R`E(>03n}y_5GWK!6Y8v9!5XD(s2bTWB#fXEQOk1#J?=CsM@06hkSy(nN?{OG8tqDlKV2#wW$%~rJNy0})L%wGrAmeBl=9eNE}p2CQM*cN+1yF!Af*a2pjuU`dJsU)B9I)MTj0AON!SM))E<jQBIez`%@+w4xQil*!E6Nti+nzR83aMW3ZKVc=5e^Iw*`VV&di;asi^=6f>a8X+Hq@ser}e-VY49sgfs@hx<o1!0}8c_`^G$*#bV7`rNE}qEL@k!6$+)Cua(R%a#^eyA+)N~n(gZX$@B_zXF+dWSp~H`0AA(rJ+Nb8Sq!Sxau!?Wv02<c5Jfqx*(LKncUi1dLu)J+-{XV*7UPzJ&7NUz1UPpkkXE$DW!-WFZ2{DaF0M>*tzPbu1ab%O&dzZ((Jj;=yT$Xs)?f<dE&<#7cDYJx3+?T>bjx#6*KXi2fXwhVLmmW1qDa!4so2>I8h<n#^}7EDpcQ7<'

def _features(gray, cv2, np):
    h,w=gray.shape
    return np.stack([cv2.resize(gray[int(t*h):int(b*h),int(l*w):int(r*w)],
                   (24,12),interpolation=cv2.INTER_AREA).reshape(-1)
                   for l,t,r,b in _CORNERS])

def _matches(gray, target, cv2, np):
    v=_features(gray,cv2,np).astype('float32')
    v-=v.mean(axis=1,keepdims=True)
    norm=np.linalg.norm(v,axis=1,keepdims=True)
    return bool(np.min(norm)>10 and np.min(np.sum(v/norm*target,axis=1))>=.92)

def detect(source,start,duration,cancel_event=None):
    if not 4<=duration<=300:return ()
    from .framing_ai import MODEL,score
    if not MODEL.is_file():return ()
    import cv2
    import numpy as np
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    cap=cv2.VideoCapture(str(source))
    try:
        w,h=cap.get(cv2.CAP_PROP_FRAME_WIDTH),cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        if not h or not 1.74<=w/h<=1.82:return ()
        target=np.frombuffer(zlib.decompress(base64.b85decode(_SIGNATURE)),np.uint8).reshape(4,-1).astype('float32')
        target-=target.mean(axis=1,keepdims=True)
        target/=np.linalg.norm(target,axis=1,keepdims=True)
        net=None; hits=0
        for q in (.045,.23,.5,.77,.95):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+q*duration)*1000)
            ok,bgr=cap.read()
            if not ok or not _matches(cv2.cvtColor(bgr,cv2.COLOR_BGR2GRAY),target,cv2,np):return ()
            if net is None:net=cv2.FaceDetectorYN.create(str(MODEL),'',(320,320),.60,.3,100)
            hits+=bool((score(cv2,net,bgr,_CAMERA) or 0)>=.80)
        if hits<3:return ()
        sw,sh=320,180
        args=['ffmpeg','-v','error','-nostdin','-threads','1','-ss',f'{start:.6f}','-i',str(source),
              '-t',f'{duration:.6f}','-an','-vf',f'fps=4,scale={sw}:{sh}:flags=area,format=gray',
              '-c:v','rawvideo','-threads','1','-f','rawvideo','pipe:1']
        r=subprocess.run(args,capture_output=True,timeout=55,check=False)
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        if r.returncode or len(r.stdout)%(sw*sh):return ()
        samples=np.frombuffer(r.stdout,np.uint8).reshape(-1,sh,sw)
        if len(samples)<math.floor(duration*4)-2:return ()
        for f in samples:
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if not _matches(f,target,cv2,np):return ()
        return _CAMERA
    except InterruptedError:
        raise
    except (cv2.error,ValueError,OSError,subprocess.TimeoutExpired):
        return ()
    finally:
        cap.release()
