"""Game-specific DEV witness: customer-reference card → before/after result → score.
Output is a subevent candidate only; never authorizes publishing or global story completion.
"""
import cv2,numpy as np
from dataclasses import dataclass
CARD=[(542,33,562,52),(615,148,634,166)]
LABELS=[(197,71,237,91),(412,68,452,88)]
def feat(img,low=65,high=140):return cv2.Canny(cv2.cvtColor(img,cv2.COLOR_BGR2GRAY),low,high)
def templates(img,boxes,low,high):
 e=feat(img,low,high);return [e[y:Y,x:X] for x,y,X,Y in boxes]
def match(e,boxes,ts,dx,dy):
 return [float(cv2.matchTemplate(e[y-dy:Y+dy,x-dx:X+dx],t,cv2.TM_CCOEFF_NORMED).max()) for (x,y,X,Y),t in zip(boxes,ts)]
def score_present(img):
 p=img[298:343,289:356];hsv=cv2.cvtColor(p,cv2.COLOR_BGR2HSV)
 mask=(hsv[:,:,2]>190).astype(np.uint8)*255
 _,_,stat,_=cv2.connectedComponentsWithStats(mask)
 digits=[row for row in stat[1:] if row[0]>=4 and row[0]<=45 and 2<=row[1]<=10 and 10<=row[2]<=28 and 28<=row[3]<=39 and row[4]>=200 and row[0]+row[2]<=65]
 return len(digits)>=2
class Detector:
 def __init__(self,ref_card,ref_result):
  self.card=templates(ref_card,CARD,45,95);self.result=templates(ref_result,LABELS,65,140)
 def frame(self,img):
  if img is None or img.shape[:2]!=(360,640):return None
  a,b=match(feat(img,45,95),CARD,self.card,3,3);c,d=match(feat(img),LABELS,self.result,8,6)
  l=c>=.65 and d>=.65
  return {'card':a>=.5 and b>=.3 and not l,'result_label':l,'score':l and score_present(img)}
@dataclass
class Witness:
 state:str='UNKNOWN'
 start:float|None=None
 candidate:float|None=None
 score_seen:float|None=None
 last_result:float|None=None
 seen:float|None=None
 before_card:bool=False
 absence:int=0
 card_run:int=0
 score_run:int=0
 score_candidate:float|None=None
 # Require two consecutive time samples; missing data never becomes proof.
 def feed(self,t,obs):
  if self.seen is not None and t<=self.seen:return None
  if obs is None or self.seen is not None and t-self.seen>1.6:
   self.card_run=self.score_run=self.absence=0
   self.start=None;self.candidate=None;self.score_seen=None;self.last_result=None;self.score_candidate=None;self.before_card=False;self.state='UNKNOWN'
   if obs is None:
    self.seen=None;return None
  self.seen=t
  if obs['card']:
   self.absence=0;self.card_run+=1
   if self.card_run==1:self.candidate=t
   if self.card_run==2 and self.before_card and self.score_seen is None and self.start is None:
    self.start=self.candidate;self.state='OPEN'
   self.score_run=0
  else:
   self.card_run=0
   if not obs['result_label']:self.before_card=True
  if obs['score']:
   self.score_run+=1;self.last_result=t;self.absence=0
   if self.score_run==1:self.score_candidate=t
   if self.score_run==2:self.score_seen=self.score_candidate;self.state='RESULT'
  else:self.score_run=0
  if self.score_seen is not None:
   if not obs['result_label'] and not obs['card']:self.absence+=1
   else:self.absence=0
   if self.absence>=2:
    end=self.last_result if self.last_result is not None else self.score_seen
    r={'state':'COMPLETE_GAME_SUBEVENT' if self.start is not None else 'PARTIAL_START_UNKNOWN','begin':self.start,'end':end,'confirmation':t,'result_first':self.score_seen,'publish_authorized':False,'story_complete':False}
    self.start=None;self.score_seen=None;self.last_result=None;self.candidate=None;self.absence=0;self.state='UNKNOWN';self.before_card=True
    return r
  return None

# Compact binary edge templates only; no source frames.
def default_detector():
 import base64
 obj=Detector.__new__(Detector)
 obj.card=[np.frombuffer(base64.b64decode(b),dtype=np.uint8).reshape(s) for s,b in [((19, 20), 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAD///////////////////8AAAD//wAAAAAAAAAAAAAAAAAAAAAAAP8AAP//////////////AAAAAAAA/wD/AAAAAAAAAAAAAAAAAAAAAAD/AP8AAAAAAAAAAAAAAAAAAAAAAP8A/wAAAAAAAAAAAAAAAAAA/wAA/wD/AAAAAAAAAAAAAAAAAAAA/wD/AP8AAAAAAAAAAAAAAAAAAAD/AP8A/wAAAAAAAAAAAAAAAAAAAP8A/wD/AAAAAAAAAAAAAAAAAAAA/wD/AP8AAAAAAAAAAAAAAAAAAAD/AP8A/wAAAAAAAAAAAAAAAAAAAP8A/wD/AAAAAAAAAAAAAAAAAAAA/wD/AP8AAAAAAAAAAAAAAAAAAAD/AP8A/wAAAAAAAAAAAAAAAAAAAP8A/wD/AAAAAAAAAAAAAAAAAAA='), ((18, 19), 'AAAAAAAAAAAAAAAAAP8A/wAAAAAAAAAAAAAAAAAAAAD/AP8AAAAAAAAAAAAAAAAAAAAA/wD/AAAAAAAAAAAAAAAAAAAAAP8A/wAAAAAAAAAAAAAAAAAAAAD/AP8AAAAAAAAAAAAAAAAAAAAA/wD/AAAAAAAAAAAAAAAAAAAAAP8A/wAAAAAAAAAAAAAAAAAAAAD/AP8AAAAAAAAAAAAAAAAAAAAA/wD/AAAAAAAAAAAAAAAAAAAAAP8A/wAAAAAAAAAAAAAAAAAAAAD/AP8AAAD//////////////////wD/AAAAAAAAAAAAAAAAAAAAAAAA/wAAAP///////////////////wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP8AAP//AAD//wAAAAAAAAAAAAAAAAAAAAAAAAAAAAD///8AAAAAAAAAAAAAAAAAAAAAAAD//wAA')]]
 obj.result=[np.frombuffer(base64.b64decode(b),dtype=np.uint8).reshape(s) for s,b in [((20, 40), 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP////8AAAAA/////wD//////wAA////AAAAAAD/AAAAAAAAAAAAAAD/AAAAAP///wAA/wD/AAAAAAD/AP8A/////wAA////AAAAAAAAAAAA/wD//wD/AAAA/////wD///8AAAD/AP8AAP8AAP8A/wAAAAAAAAAAAP8AAP8A/wAAAAD/AP8A/wD//wAA/wD/AAD/AAD/AP8AAAAAAAAAAAD/AP8AAP8A/wAA/wD/AP8AAP8AAP8A/wAA/wAA/wD/AAAAAAAAAAAA/wAAAP8AAAAA//8A/wD/AP//AAD/AP8AAP8AAP8A/wAAAAAAAAAAAP8A//8AAP8AAAAAAP8A////AAAA/wD/AP8A//8AAP8AAAAAAAAAAAD/AP8AAAD/AAAA/wD/AAAAAAD/AP8A/wD/AAAAAP8AAAAAAAAAAAAA/wAAAAAAAP///wAA////////AAD///8A////////AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP///wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='), ((20, 40), 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAD/////AAAA//8AAAAAAAD/AAAAAAAA/wAAAAAAAAAAAAAAAAAAAAD/AAAA/wAAAP8A/wAAAP//AP8A/wD/AP8AAAAAAAAAAAAAAAAAAAAA/wD///8AAP8AAAD/AP8A/wD/AP8A/wD/AAAAAAAAAAAAAAAAAAAAAP8A/wAAAAD/AP8A/wD/AP8A/wD/AP8A/wAAAAAAAAAAAAAAAAAAAAD/AAAA/wD/AAAAAP8A/wD/AP8A/wD/AP8AAAAAAAAAAAAAAAAAAAAAAP//AP8A/wD/AP8A/wAA/wD/AP8A/wD/AAAAAAAAAAAAAAAAAAAAAP8AAAAAAAAAAAAAAP8AAP8A/wD///8A/wAAAAAAAAAAAAAAAAAAAAAAAAAA/wAA/////wD/AAD/AP8AAAAAAP8AAAAAAAAAAAAAAAAAAAAA//////////8AAP////8A/wAA//////8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')]]
 return obj
