"""Curated CC0 tracks. Imports are limited to fixed publisher media URLs."""
from urllib.parse import quote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import URLError

COMMONS = 'https://commons.wikimedia.org/wiki/File:'
WIKI_AUDIO = 'https://upload.wikimedia.org/wikipedia/commons/'
OGA = 'https://opengameart.org/content/'
OGA_AUDIO = 'https://opengameart.org/sites/default/files/'
LICENSE = 'https://creativecommons.org/publicdomain/zero/1.0/'
JUNKALA = 'Juhani Junkala'


def _wiki(title, artist, style, path):
    return title, artist, style, COMMONS + quote(path.rsplit('/', 1)[-1]), WIKI_AUDIO + path


def _oga(title, artist, style, page, filename):
    return title, artist, style, OGA + page, OGA_AUDIO + quote(filename)


CATALOG = {
    'thoughtness': _wiki('Thoughtness', 'Kian Moretz', 'Instrumental leve', '8/89/Thoughtness.ogg'),
    'piano': _wiki('Piano em mi maior', 'Roux', 'Piano · vinheta', '6/6f/E_major_piano.ogg'),
    'meadow-thoughts': _oga('Meadow Thoughts', 'Écrivain', 'Harpa · calma · paisagem', 'meadow-thoughts', 'Meadow Thoughts.ogg'),
    'old-tower': _oga('The Old Tower Inn', 'RandomMind', 'Folk medieval · alegre', 'medieval-the-old-tower-inn', 'The_Old_Tower_Inn_1.mp3'),
    'dark-forest': _oga('Dark Forest Theme', 'cynicmusic', 'Violão · cordas · mistério', 'dark-forest-theme', 'GameMusic_ForestTheme_24_0.mp3'),
    'insistent': _oga('Insistent', 'yd', 'Ambiente · suspense', 'insistent-background-loop', 'Insistent_0.ogg'),
    'vampires-piano': _oga("Vampire's Piano", 'TAD', 'Piano · dramática', 'vampires-piano', 'vampires_piano_8.mp3'),
    'determined-pursuit': _oga('Determined Pursuit', 'Emma_MA', 'Orquestra · ação · perseguição', 'determined-pursuit-epic-orchestra-loop', 'determined_pursuit_preview.mp3'),
    'boss-fight': _oga('Boss Fight', JUNKALA, 'Games · 8-bit · batalha', '4-chiptunes-adventure', 'Juhani Junkala [Chiptune Adventures] 3. Boss Fight.ogg'),
    'stage-one': _oga('Stage 1', JUNKALA, 'Chiptune · retrô · animada', '4-chiptunes-adventure', 'Juhani Junkala [Chiptune Adventures] 1. Stage 1.ogg'),
}


def entries():
    return [
        dict(id=k, title=t, artist=a, style=s, license='CC0 1.0', license_url=LICENSE,
             source=source, preview=audio)
        for k, (t, a, s, source, audio) in CATALOG.items()
    ]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kw):
        return None


def import_track(store, pid, key):
    if not isinstance(key, str) or key not in CATALOG:
        raise ValueError('Trilha fora do catálogo')
    title, author, _, _, audio = CATALOG[key]
    try:
        request = Request(audio, headers={'User-Agent': 'CortaLiveStudio/1.0 (user-selected CC0 audio)'})
        with build_opener(NoRedirect).open(request, timeout=10) as response:
            size = int(response.headers.get('Content-Length', '0'))
            if not 0 < size <= 10 * 1024**2:
                raise ValueError('Trilha acima do limite ou indisponível')
            ext = audio.rsplit('.', 1)[-1]
            return store.ingest(pid, response, size, f'{title} - {author} (CC0).{ext}')
    except (URLError, TimeoutError) as exc:
        raise ValueError('Não foi possível baixar a trilha agora') from exc
