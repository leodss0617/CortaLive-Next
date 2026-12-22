"""Conservative publication suggestions from literal action phrases, no model calls."""
import re
from publisher_local.metadata import clean,normalized,words,repetitive,suggest,TOPICS
from publisher_local.queue_local import clip_path,digest

# A small general vocabulary of common spoken intentions. Unknown actions are
# left for manual review rather than guessed from a noisy transcript.
ACTIONS=set('liberar comprar vender buscar pegar recuperar encontrar resolver terminar começar ganhar perder voltar chegar abrir fechar trocar consertar entregar ajudar sair entrar jogar passar salvar pagar escolher preparar fazer conseguir pular saltar explorar investigar'.split())
MODALS=re.compile(r'\b(consigo|consegue|conseguimos|vou|vamos|vai|quero|queremos|preciso|precisamos|pretendo)\s+([^.!?;:,]{4,120})',re.I)

def literal_action(evidence):
    for match in MODALS.finditer(evidence):
        before=normalized(evidence[max(0,match.start()-40):match.start()])
        body=match.group(2).strip()
        # Spoken obligation ("vou ter que ...") is not a completed action.
        body=re.sub(r'^ter\s+(?:que|de)\s+','',body,flags=re.I)
        if re.match(r'^(?:pular|saltar)\s+com\s+(?:essa|esta|a|uma)\s+moto\b',body,re.I):
            if not re.search(r'\b(?:nao|nunca|nem)\b',normalized(body)) and not re.search(r'\b(?:nao|nunca|nem)\s*$',before):
                return 'pular de moto'
        if re.search(r'\b(?:nao|nunca|nem)(?:\s+(?:mais|mesmo|ainda))?\s*$',before) or any(w in ('nao','nunca','nem') for w in words(normalized(body))):
            continue
        # Prefer the final coordinated action, avoiding unclear earlier nouns.
        phrase=re.split(r'\s+e\s+',body,flags=re.I)[-1].strip()
        tokens=words(normalized(phrase))
        if not 2<=len(tokens)<=7 or tokens[0] not in ACTIONS or len(phrase)>65:
            continue
        if any(w in ('se','quando','porque','mas','porem','talvez','ou') for w in tokens):
            continue
        if not re.fullmatch(r'[\wÀ-ÿ]+(?:\s+[\wÀ-ÿ]+){1,6}',phrase):
            continue
        # Deictic fragments have no usable subject or object.
        if tokens[0] in ('voltar','chegar','ir','sair','entrar','fazer','passar') and (
            len(tokens)<4 or all(t in ('pra','para','ca','la','aqui','ali','ai','isso','isto','essa','esse','essas','esses','coisa','coisas','agora','de','novo') for t in tokens[1:])
            or re.search(r'\b(?:esses|essas)\b.+\b(?:ai|aqui|ali)\s*$',normalized(phrase))):
            continue
        if tokens[-1] in ('o','a','os','as','um','uma','de','do','da','para','com','e'):
            continue
        return phrase
    return None

# A narrowly grounded alternative when a speaker describes a place to explore.
# Never include an uncertain game name or claim that the action was completed.
EXPLORATION=re.compile(r'\b(?:tem|existe)\s+(?:(?:mais\s+)?(?:uma?|outra|outro)\s+){1,2}(fazenda|aeroporto|tunel|caverna|floresta|cidade|galpao|predio|regiao)\s+(?:aqui\s+)?que\s+da\s+(?:pra|para)\s+(explorar|investigar)\b')
PLACES={'tunel':'túnel','galpao':'galpão','predio':'prédio','regiao':'região'}
def exploration_action(text):
    for sentence in re.split(r'(?<=[.!?])\s+',clean(text)):
        norm=normalized(sentence)
        if re.search(r'\b(?:nao|nunca|nem|talvez|se)\b',norm):continue
        match=EXPLORATION.search(norm)
        if match:
            place,action=match.groups()
            qualifier='outra' if place in ('fazenda','caverna','floresta','cidade','regiao') else 'outro'
            if not re.search(r'\boutr[ao]\b',match.group(0)):qualifier='a' if qualifier=='outra' else 'o'
            return action+' '+qualifier+' '+PLACES.get(place,place),sentence
    return None,None

def conservative_caption(name,text):
    text=clean(text)
    if repetitive(text):raise ValueError('Transcrição repetitiva; revise o vídeo.')
    # Require at least two independent sentences with exploration-related
    # evidence before combining subjects from the entire transcript.
    sentences=list(dict.fromkeys(re.split(r'(?<=[.!?])\s+',text)))
    locations={'fazenda':('fazenda','fazendas'),'aeroporto':('aeroporto','aeroportos'),'túnel':('tunel','tuneis'),'cidade':('cidade','cidades'),'mapa':('mapa','mapas'),'galpão':('galpao','galpoes')}
    grounded=[]
    for sentence in sentences:
        n=normalized(sentence)
        if re.search(r'\b(?:nao|nunca|nem|talvez)\b',n):continue
        if not re.search(r'\b(?:explorar|explorando|descobriu|descobrir|descobrimos|mapa|ver|investigar|conhecer)\b',n):continue
        locs=[label for label,forms in locations.items() if any(re.search(r'\b'+form+r'\b',n) for form in forms)]
        if locs:grounded.append((sentence,locs))
    places=list(dict.fromkeys(place for _,locs in grounded for place in locs))
    if len(grounded)>=2 and len(places)>=2 and any(re.search(r'\b(?:explorar|explorando|descobriu|descobrir|descobrimos|investigar)\b',normalized(x)) for x,_ in grounded):
        a,b=places[:2]
        articles={'fazenda':'a','cidade':'a','aeroporto':'o','túnel':'o','mapa':'o','galpão':'o'}
        phrase='Exploração: '+a+' e '+b
        tag=re.sub(r'[^\w]','',clean(name))
        return {'titulo':phrase,'descricao':'Na conversa, há referências a '+articles[a]+' '+a+' e '+articles[b]+' '+b+'.',
                'hashtags':' '.join((['#'+tag] if tag else [])+['#Exploracao','#Clipes','#Lives']),
                'evidencia':clean(' '.join(x for x,_ in grounded))[:400]}
    evidence=suggest('',name,text).get('excerpt','')
    phrase=literal_action(evidence)
    if not phrase:
        # Other sentences may contain a clearer action than the longest excerpt.
        for candidate in re.split(r'(?<=[.!?])\s+',text):
            if 12<=len(candidate)<=260 and not repetitive(candidate):
                phrase=literal_action(candidate)
                if phrase:
                    evidence=candidate
                    break
    if not phrase:
        phrase,extra=exploration_action(text)
        if phrase:evidence=extra
    if not phrase:raise ValueError('Não há ação clara no trecho selecionado; revise o vídeo manualmente.')
    # Remove only redundant location fillers and a clear English vehicle noun.
    phrase=re.sub(r'\s+(?:aqui|ali|agora)$','',phrase,flags=re.I)
    phrase=re.sub(r'\b(esse|este|aquele|o|um)\s+car\b',r'\1 carro',phrase,flags=re.I)
    if not 2<=len(words(phrase))<=7 or len(phrase)>44:
        raise ValueError('Ação longa ou incompleta; revise o vídeo.')
    tags=[]
    tag=re.sub(r'[^\w]','',clean(name))
    if tag:tags.append('#'+tag)
    norm=normalized(phrase)
    emoji=''
    if re.search(r'\bcarros?\b',norm):
        tags.append('#Carros')
        emoji=' 🚗'
    if re.search(r'\bmotos?\b',norm):
        tags.append('#Moto')
        emoji=' 🏍️'
    if re.search(r'\bmissao\b',normalized(evidence)):
        tags.append('#Missao')
    for label,terms in TOPICS.items():
        if any(re.search(r'\b'+re.escape(normalized(t))+r'\b',normalized(evidence)) for t in terms):
            tags.append(label.replace(' ',''))
    tags.extend(['#Clipes','#Lives'])
    return {'titulo':phrase[0].upper()+phrase[1:]+'?'+emoji,
            'descricao':'Na conversa, fala-se em '+phrase+'.',
            'hashtags':' '.join(dict.fromkeys(tags[:5])),
            'evidencia':evidence}

def safe_preview(q,ident):
    row=q.db.execute('SELECT * FROM clips WHERE id=?',(ident,)).fetchone()
    if not row:raise ValueError('Clipe não encontrado.')
    cached=q.db.execute('SELECT text,digest FROM publication_transcripts WHERE clip_id=?',(ident,)).fetchone()
    if not cached or cached['digest']!=row['digest']:
        raise ValueError('Transcrição ausente ou de outra versão do vídeo.')
    if digest(clip_path(q.source,row['filename']))!=row['digest']:
        raise ValueError('Vídeo alterado.')
    return conservative_caption(row['source_name'],cached['text'])
