import json
from pathlib import Path
import pytest
from core.clip_reedit import actions, with_extension, EditSourceUnavailable

def synthetic(tmp, count=3):
    conn=tmp/'connection_01';conn.mkdir()
    rows=[];files=[]
    for i in range(count):
        f=conn/f'seg_{i:06d}.ts';f.write_bytes(b'x'*200)
        files.append(f);rows.append({'path':str(f), 'connection':conn.name, 'dur':20})
    return files,rows

def save(tmp,rows):
    (tmp/'capture-timeline.json').write_text(json.dumps(rows))

def test_contiguous_recorded_tail_extends_same_original(tmp_path):
    f,rows=synthetic(tmp_path);save(tmp_path,rows)
    manifest={'offset':3.,'duration':11.,'available':20.,'job_id':'a'*32}
    original=(manifest,[f[0]])
    assert actions(original,tmp_path)==['extend_10','extend_20','extend_30']
    m,media=with_extension(original,tmp_path,'extend_20')
    assert m['duration']==31 and m['offset']==3 and media[:2]==f[:2]
    assert manifest['duration']==11 and original[1]==[f[0]]

def test_blocks_across_reconnect_do_not_extend(tmp_path):
    f,rows=synthetic(tmp_path,2)
    other=tmp_path/'connection_02';other.mkdir()
    next_file=other/f[1].name;next_file.write_bytes(b'z'*200)
    rows[1].update(path=str(next_file),connection=other.name)
    save(tmp_path,rows)
    original=({'offset':0,'duration':18,'available':20},[f[0]])
    assert actions(original,tmp_path)==[]
    with pytest.raises(EditSourceUnavailable):with_extension(original,tmp_path,'extend_10')

def test_missing_later_block_does_not_invalidate_confirmed_tail(tmp_path):
    f,rows=synthetic(tmp_path);save(tmp_path,rows);f[2].unlink()
    original=({'offset':0,'duration':18.,'available':20.},[f[0]])
    assert actions(original,tmp_path)==['extend_10','extend_20']
    with pytest.raises(EditSourceUnavailable):with_extension(original,tmp_path,'extend_30')

def test_existing_finalized_source_without_timeline_can_extend(tmp_path):
    f,_=synthetic(tmp_path,1)
    old=({'offset':3,'duration':2,'available':20},[f[0]])
    assert actions(old,tmp_path)==['extend_10']
    assert actions(({'offset':3,'duration':2},[f[0]]),tmp_path)==[]
    assert with_extension(old,tmp_path,'content') is old

def test_symlink_or_gap_cannot_extend(tmp_path):
    f,rows=synthetic(tmp_path)
    link=f[1];link.unlink();link.symlink_to(f[2]);save(tmp_path,rows)
    original=({'offset':0,'duration':19,'available':20},[f[0]])
    assert actions(original,tmp_path)==[]
    rows.pop(1);save(tmp_path,rows)
    assert actions(original,tmp_path)==[]

def test_existing_five_minute_clip_can_extend_only_explicitly(tmp_path):
    f,_=synthetic(tmp_path,1)
    m={'offset':5,'duration':300,'available':340}
    updated,media=with_extension((m,f),tmp_path,'extend_30')
    assert updated['duration']==330 and m['duration']==300 and media==f
