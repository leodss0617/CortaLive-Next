from pathlib import Path
import sys
p=Path(sys.argv[1])/'android/app/src/main/java/br/com/cortalive/next/InlineKickChat.java'
s=p.read_text()
assert 'private final LinearLayout panel,header;' in s, 'Cabeçalho não pode ser ocultado separadamente'
assert 'header.setVisibility(View.GONE);' in s
assert 'private void failure(){failed=true;header.setVisibility(View.VISIBLE);' in s
assert 'private void load(){failed=false;header.setVisibility(View.GONE);' in s
assert 'if(!failed&&isPage(u,channel))header.setVisibility(View.GONE);' in s
assert 'retry.setOnClickListener(v->{if(channel!=null)load();})' in s
assert 'browser.loadUrl(page(channel))' in s
print('7 verificações: sem cabeçalho em uso normal, botão de recuperação somente quando necessário.')

