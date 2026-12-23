from pathlib import Path
import sys
r=Path(sys.argv[1]);s=(r/'android/app/src/main/java/br/com/cortalive/next/InlineKickChat.java').read_text()
css=(Path(sys.argv[2])/'web/style.css').read_text()
assert 's.setTextZoom(85)' in s,'Chat ainda usa tamanho de texto padrão'
assert 'header.setVisibility(View.GONE)' in s and 'Chat oficial da Kick' not in s
assert 'dp(owner,44)' in s and 'setContentDescription("Recarregar chat da Kick")' in s
assert 'height:min(340px,44svh)' in css
assert "browser.loadUrl(page(channel))" in s and "s.setAllowFileAccess(false)" in s
print('5 verificações: chat compacto, atualização acessível e isolamento preservados.')

