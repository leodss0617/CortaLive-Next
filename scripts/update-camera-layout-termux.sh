#!/data/data/com.termux/files/usr/bin/bash
# Atualiza somente a identidade do modo câmera única sem interromper gravações.
set -Eeuo pipefail
SYNC="$HOME/.cortalive-repo-sync"
LIVE="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
COMMIT="464fd667d1f568d69cc58b1815963bd8e4011152"
BACKUP="$HOME/CortaLive-Backups/camera-layout-$(date +%Y%m%d-%H%M%S)"
PATCH="$(mktemp)"
STOPPED=0
UPDATED=0
cleanup() { rm -f "$PATCH"; }
rollback() {
  rc=$?
  trap - EXIT
  if [ "$STOPPED" = 1 ]; then
    if [ "$UPDATED" = 1 ]; then
      echo "Falha na validação. Restaurando arquivos anteriores."
      cp -p "$BACKUP/layout_v3.py" "$LIVE/core/layout_v3.py" || true
      cp -p "$BACKUP/engine.py" "$LIVE/core/engine.py" || true
    fi
    bash "$LIVE/scripts/termux-server.sh" start || true
  fi
  cleanup
  exit "$rc"
}
trap cleanup EXIT
[ -d "$SYNC/.git" ] && [ -f "$LIVE/core/engine.py" ] && [ -f "$LIVE/scripts/termux-server.sh" ] || {
  echo "Instalação ou repositório não encontrados; nada foi alterado."; exit 1;
}
echo "1/6 Atualizando cópia do GitHub (sem tocar no motor)."
git -C "$SYNC" pull --ff-only origin main
git -C "$SYNC" cat-file -e "$COMMIT^{commit}"
git -C "$SYNC" diff "$COMMIT^" "$COMMIT" -- core/layout_v3.py core/engine.py > "$PATCH"
[ -s "$PATCH" ] || { echo "Patch não encontrado."; exit 1; }
ALREADY_APPLIED=0
if (cd "$LIVE" && git apply -R --check "$PATCH" 2>/dev/null); then
  ALREADY_APPLIED=1
  echo "Código atualizado já está no disco; ainda será conferido se o motor precisa reiniciar."
fi
echo "2/6 Conferindo personalizações do código local."
if [ "$ALREADY_APPLIED" = 0 ] && ! (cd "$LIVE" && git apply --check "$PATCH"); then
  echo "BLOQUEADO: alterações locais impedem aplicar o patch com segurança. Motor não reiniciado."
  exit 2
fi
echo "3/6 Conferindo se há live, marcação ou edição ativa."
python - "$DATA" <<'PY'
import json, pathlib, sqlite3, subprocess, sys, urllib.request
root=pathlib.Path(sys.argv[1]); db=root/'next.sqlite3'; token=root/'token.txt'
active=('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')
if db.is_file():
    try:
        with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True,timeout=5) as c:
            j=c.execute('SELECT COUNT(*) FROM jobs WHERE state IN ('+','.join('?' for _ in active)+')',active).fetchone()[0]
            m=c.execute("SELECT COUNT(*) FROM marks WHERE status IN ('pending','rendering')").fetchone()[0]
    except Exception as e: sys.exit('BLOQUEADO: não foi possível ler o estado do banco: '+type(e).__name__)
    if j or m: sys.exit('BLOQUEADO: '+str(j)+' trabalho(s) e '+str(m)+' marcação(ões) pendentes. Tente depois.')
try:
    with urllib.request.urlopen('http://127.0.0.1:8766/health',timeout=3) as h:
        if h.status!=200: raise RuntimeError('health indisponível')
except (OSError,TimeoutError): pass
else:
    if not token.is_file(): sys.exit('BLOQUEADO: não é possível autenticar a consulta de segurança.')
    req=urllib.request.Request('http://127.0.0.1:8766/api/status',headers={'Cookie':'cortalive_session='+token.read_text().strip()})
    try:
        with urllib.request.urlopen(req,timeout=6) as h: state=json.load(h)
    except Exception as e: sys.exit('BLOQUEADO: não foi possível conferir a API: '+type(e).__name__)
    render=state.get('render') or {}
    if state.get('active_captures') or (render.get('current') or {}).get('kind') or render.get('queued'):
        sys.exit('BLOQUEADO: motor gravando ou editando. Tente depois.')
processes=subprocess.run(['ps','-A','-o','args='],capture_output=True,text=True,check=True).stdout.splitlines()
if any(('ffmpeg' in p or 'streamlink' in p) and 'ps -A' not in p for p in processes):
    sys.exit('BLOQUEADO: FFmpeg/Streamlink em execução. Tente depois.')
print('Nenhuma gravação ou edição encontrada.')
PY
echo "4/6 Criando backup local dos arquivos que serão alterados."
mkdir -p "$BACKUP"
cp -p "$LIVE/core/layout_v3.py" "$BACKUP/layout_v3.py"
cp -p "$LIVE/core/engine.py" "$BACKUP/engine.py"
trap rollback EXIT
echo "5/6 Parando motor pelo supervisor (com verificação de segurança)."
bash "$LIVE/scripts/termux-server.sh" stop
STOPPED=1
if [ "$ALREADY_APPLIED" = 0 ]; then
  (cd "$LIVE" && git apply --check "$PATCH" && git apply "$PATCH")
  UPDATED=1
fi
(cd "$LIVE" && python -m compileall -q core/layout_v3.py core/engine.py)
(cd "$LIVE" && PYTHONPATH="$LIVE" python -m unittest discover -s "$SYNC/tests" -p test_layout_v3.py -q)
echo "6/6 Iniciando motor atualizado."
bash "$LIVE/scripts/termux-server.sh" start
curl -fsS --max-time 7 http://127.0.0.1:8766/health >/dev/null
STOPPED=0
trap cleanup EXIT
echo "SUCESSO: layout atualizado e motor online. Backup: $BACKUP"
