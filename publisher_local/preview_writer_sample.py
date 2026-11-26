"""Read-only sample benchmark. No queue, video or publication writes."""
import fcntl
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from publisher_local.context_audio import idle, guarded_run
from publisher_local.local_writer import HOME, MODELS, prompt, writer_command, parse_line, content_guard

TEXT = ("A fazenda que a gente descobriu um bagulho também legal, mano. "
        "Tem muita coisa aqui nas áreas que a gente não viu, o aeroporto. "
        "Acho que esse aeroporto eu desci, né, mano? "
        "Tem uma outra fazenda aqui que dá pra explorar. "
        "Tem um monte de bagulho que dá pra ver aqui, mano. "
        "Isso aqui é um túnel, né?")

def main():
    q = SimpleNamespace(home=HOME,source=Path.home()/'.cortalive-termux')
    def check():
        if not idle(q):
            raise RuntimeError('Motor ocupado; teste interrompido.')
    check()
    with (HOME/'context.lock').open('a') as lock:
        deadline=time.monotonic()+90
        while True:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic()>deadline:raise RuntimeError('Analisador ocupado.')
                time.sleep(1)
        mem=next(int(x.split()[1]) for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:'))
        if mem<2500000:raise RuntimeError('Memória disponível abaixo de 2,5 GB; teste adiado.')
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            p=Path(tmp)/'prompt.txt'
            out=Path(tmp)/'output.txt'
            p.write_text(prompt('gabepeixe',TEXT,'titulo',TEXT),encoding='utf8')
            start=time.monotonic()
            print('TESTANDO QWEN 1.5B — NOVA INSTRUÇÃO',flush=True)
            guarded_run(['bash','-c','out=$1; shift; exec "$@" > "$out"','sample',str(out)]+writer_command(p,MODELS['1.5b']),180,check)
            raw=out.read_text(encoding='utf8')
            print('RESPOSTA:',raw)
            try:
                title=parse_line(raw,'titulo')
                content_guard(title,TEXT)
                print('VALIDAÇÃO LEXICAL PRELIMINAR OK:',title)
            except ValueError as e:
                print('REJEITADO:',e)
            print('TEMPO:',round(time.monotonic()-start,1),'segundos')
    print('TESTE CONCLUIDO — nenhum título gravado ou publicado.')

if __name__=='__main__':main()
