from pathlib import Path
import sys
p=Path(sys.argv[1])
base=p/'android/app/src/main/java/br/com/cortalive/next'
game=(base/'InlinePokeIdle.java').read_text()
main=(base/'MainActivity.java').read_text()
assert 'void preload()' in game, 'Falta pré-carregamento nativo'
f=game.split('void preload(){',1)[1].split('private void place()',1)[0]
assert 'if(loaded)return;' in f and 'panel.setVisibility(View.INVISIBLE)' in f and 'load();' in f
assert 'FLAG_KEEP_SCREEN_ON' not in f and 'View.VISIBLE' not in f.replace('View.INVISIBLE','')
p=main.split('if("park".equals(geometry))',1)[1].split('if(geometry.isEmpty())',1)[0]
assert 'new InlinePokeIdle' in p and 'inlineGame.preload();' in p and 'inlineGame.park();' in p
assert 'if(!trustedInlineDashboard()){hideInline();return;}' in main
assert 'if(!loaded)load();' in game
assert 'game.loadUrl(GameOrigin.HOME)' in game
print('7 verificações: carregamento único, invisível, origem autorizada, abertura normal preservada.')

