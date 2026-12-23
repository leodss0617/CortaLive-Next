from pathlib import Path
import sys
r=Path(sys.argv[1])
a=(r/'web/app.js').read_text(); s=(r/'web/style.css').read_text(); p=(r/'web/live-play.js').read_text(); i=(r/'web/index.html').read_text()
f=a.split('function renderPreviews(data)',1)[1].split('function clipPlayerStatus',1)[0]
assert "live-identity" in f, "Identidade do canal ainda não está compacta"
assert f.index('c.append(actions)') < f.index('c.append(meta)') < f.index('c.append(chatTools)'), 'Controles e status devem preceder o chat'
assert 'kickReader(chatSlug),kickCommentPanel(chatSlug,j.id)' in f
assert "actionButton('expand','Tela cheia'" in f and "actionButton('mark','Marcar 1:30'" in f
assert 'holder.after(wrap)' in p and 'wrap.append(caption,select,live,qualityReadout)' in p
assert 'liveplayer:not(.live-wide-player)' in s and '#tab-live .player-actions>.icon-action[hidden]' in s
assert 'style.css?v=live-chat-focus3' in i and 'app.js?v=live-chat-focus3' in i and 'live-play.js?v=live-compact-1' in i
print('8 verificações de estrutura e preservação dos controles: OK')

