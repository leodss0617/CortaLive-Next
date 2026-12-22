"""Fetch an explicitly supplied direct HTTPS media URL, without redirects or credentials."""
from contextlib import contextmanager
import http.client
import ipaddress
import re
from pathlib import Path
import shutil
import socket
import ssl
import tempfile
import time
from urllib.parse import urlsplit
from .studio_store import MAX_MEDIA

FORMATS={'video/mp4':'.mp4','video/quicktime':'.mov','video/webm':'.webm','video/x-matroska':'.mkv'}
WEB_PAGES=('youtube.com','youtu.be','youtube-nocookie.com','googlevideo.com')
def parse_link(raw):
    if not isinstance(raw,str) or len(raw)>4096 or any(ord(c)<33 or ord(c)>126 for c in raw) or '\\' in raw:
        raise ValueError('Cole um link HTTPS direto para o vídeo.')
    try:
        url=urlsplit(raw)
        host=url.hostname or ''
        if url.scheme!='https' or url.port not in (None,443) or url.username is not None or url.password is not None or url.fragment:
            raise ValueError
        if len(host)>253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?',host):
            raise ValueError
        if not url.path.startswith('/') or url.path.startswith('//'):
            raise ValueError
    except ValueError as e:
        raise ValueError('Use um link direto HTTPS de um servidor público, sem usuário ou senha na URL.') from e
    if any(host==domain or host.endswith('.'+domain) for domain in WEB_PAGES):
        raise ValueError('Links do YouTube não são links diretos de um arquivo de vídeo.')
    return host,url.path+('?' + url.query if url.query else '')

def public_ips(host):
    rows=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    result=[]
    for r in rows:
        ip=ipaddress.ip_address(r[4][0])
        if ip.version==6 and ip.ipv4_mapped:ip=ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            raise ValueError('Esse endereço não é um servidor público de vídeo.')
        if ip.version==4 and str(ip) not in result:result.append(str(ip))
    if not result:raise ValueError('Não encontrei um endereço público compatível para esse link.')
    return result[:3]

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip):
        super().__init__(host,timeout=8,context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        sock=socket.create_connection((self.ip,443),self.timeout)
        try:self.sock=self._context.wrap_socket(sock,server_hostname=self.host)
        except BaseException:
            sock.close()
            raise

@contextmanager
def fetch_video(raw,root,reserve):
    host,target=parse_link(raw)
    root=Path(root)
    deadline=time.monotonic()+120
    try:addresses=public_ips(host)
    except OSError as e:raise ValueError('O endereço do vídeo não respondeu.') from e
    for ip in addresses:
        conn=PinnedHTTPS(host,ip)
        try:
            conn.request('GET',target,headers={'Accept':'video/mp4, video/webm, video/quicktime, video/x-matroska','Accept-Encoding':'identity','Connection':'close'})
            resp=conn.getresponse()
            break
        except (OSError,http.client.HTTPException):conn.close()
    else:raise ValueError('Não consegui conectar com segurança ao servidor do vídeo.')
    try:
        with resp:
            if 300<=resp.status<400:raise ValueError('Esse link redireciona. Cole o endereço final do arquivo de vídeo.')
            if resp.status!=200:raise ValueError('O servidor não entregou o arquivo. Confira se o link continua acessível.')
            mime=(resp.getheader('Content-Type') or '').split(';')[0].strip().lower()
            if mime not in FORMATS or resp.getheader('Content-Encoding','identity').lower()!='identity':
                raise ValueError('Esse endereço não entregou um arquivo de vídeo compatível.')
            size=resp.getheader('Content-Length','')
            if not size.isascii() or not size.isdigit() or len(size)>10 or not 0<int(size)<=MAX_MEDIA:
                raise ValueError('O vídeo deve informar o tamanho e ter no máximo 512 MB.')
            if resp.getheader('Transfer-Encoding'):
                raise ValueError('O servidor precisa entregar um arquivo com tamanho conhecido.')
            size=int(size)
            if shutil.disk_usage(root).free-size*2<reserve:
                raise ValueError('Espaço insuficiente sem comprometer as gravações.')
            with tempfile.TemporaryDirectory(prefix='.cortalive-link-',dir=root) as temp:
                video=Path(temp)/('video'+FORMATS[mime])
                with video.open('xb') as dst:
                    left=size
                    while left>0:
                        if time.monotonic()>deadline:raise ValueError('O link demorou demais pra entregar o vídeo.')
                        chunk=resp.read1(min(left,128*1024))
                        if not chunk:raise ValueError('O servidor cortou a transferência do vídeo.')
                        dst.write(chunk);left-=len(chunk)
                yield video
    except (OSError,http.client.HTTPException) as e:
        raise ValueError('A conexão foi interrompida durante a importação.') from e
    finally:conn.close()
