import pytest
np=pytest.importorskip('numpy')
cv2=pytest.importorskip('cv2')
from core.dynamic_layout import rank_verified_insets, text_overlay_rows

def overlay(n=10):
    g=np.full((155,165),78,np.uint8)
    for i in range(n):
        cv2.putText(g,f'K viewer{i}: hello',(5,13+i*13),cv2.FONT_HERSHEY_SIMPLEX,.34,224,1,cv2.LINE_AA)
        # Chat emote that can be mistaken for a face.
        cv2.circle(g,(95+(i%3)*7,9+i*13),4,160,-1)
    return g

def test_chat_emotes_cannot_form_a_webcam():
    assert text_overlay_rows(overlay())

def test_webcam_single_caption_and_room_edges_are_not_chat():
    g=overlay(2)
    cv2.ellipse(g,(85,95),(24,30),0,0,360,170,-1)
    cv2.circle(g,(76,91),3,32,-1)
    cv2.circle(g,(92,91),3,32,-1)
    cv2.rectangle(g,(60,120),(111,141),144,2)
    cv2.line(g,(5,12),(5,153),165,2)
    assert not text_overlay_rows(g)

def test_plain_texture_is_not_chat():
    rng=np.random.default_rng(44)
    for i in range(5):
        image=rng.integers(30,210,size=(120,190),dtype=np.uint8)
        assert not text_overlay_rows(cv2.GaussianBlur(image,(5,5),0))


def test_dominant_chat_does_not_promote_a_weaker_irl_face_crop():
    other_person=(.61,0.,.39,.40)
    assert rank_verified_insets([(54.,other_person)],overlay_score=65.)==[]


def test_a_stronger_real_webcam_is_kept_even_with_chat_elsewhere():
    real=(.75,.13,.25,.30)
    assert rank_verified_insets([(83.,real)],overlay_score=65.)==[real]
