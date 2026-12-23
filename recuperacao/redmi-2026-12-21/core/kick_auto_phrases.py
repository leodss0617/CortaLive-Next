
"""Curated transparent chat phrases; selected by real category, not by a timer."""
from __future__ import annotations
import hashlib,re
PHRASES={
 "morning": [
  "Bom dia, pessoal!",
  "Bom dia, galera!",
  "Bom dia para quem está na live!",
  "Uma boa manhã para todos!",
  "Bom dia, turma!",
  "Bom dia a quem chegou agora!",
  "Bom dia, comunidade!",
  "Bom dia e uma ótima transmissão!",
  "Uma excelente manhã, pessoal!",
  "Bom dia a todos por aqui!"
 ],
 "afternoon": [
  "Boa tarde, pessoal!",
  "Boa tarde, galera!",
  "Boa tarde para quem está na live!",
  "Uma ótima tarde para todos!",
  "Boa tarde, turma!",
  "Boa tarde a quem chegou agora!",
  "Boa tarde, comunidade!",
  "Boa tarde e uma ótima transmissão!",
  "Uma excelente tarde, pessoal!",
  "Boa tarde a todos por aqui!"
 ],
 "night": [
  "Boa noite, pessoal!",
  "Boa noite, galera!",
  "Boa noite para quem está na live!",
  "Uma ótima noite para todos!",
  "Boa noite, turma!",
  "Boa noite a quem chegou agora!",
  "Boa noite, comunidade!",
  "Boa noite e uma ótima transmissão!",
  "Uma excelente noite, pessoal!",
  "Boa noite a todos por aqui!"
 ],
 "game": [
  "Novo momento de jogo registrado!",
  "Saiu um corte de jogo!",
  "Mais um trecho da partida registrado.",
  "Um momento do jogo ficou salvo em corte.",
  "Novo destaque do jogo registrado.",
  "Trecho de gameplay registrado em corte.",
  "Mais uma parte do jogo ficou registrada.",
  "Novo corte relacionado ao jogo.",
  "Um destaque da partida ficou registrado.",
  "Momento de jogo salvo nos cortes."
 ],
 "reaction": [
  "Novo momento de reação registrado!",
  "Saiu um novo corte de reação.",
  "Um trecho de reação ficou registrado.",
  "Mais um destaque de reação salvo.",
  "Momento de react registrado nos cortes.",
  "Novo corte relacionado à reação.",
  "Trecho do react ficou salvo em corte.",
  "Mais uma reação foi registrada em vídeo.",
  "Um momento do react ficou registrado.",
  "Destaque de reação salvo nos cortes."
 ],
 "talk": [
  "Novo trecho de conversa registrado!",
  "Saiu um corte de conversa.",
  "Um trecho da conversa ficou registrado.",
  "Mais um assunto registrado em corte.",
  "Novo destaque da conversa salvo.",
  "Trecho de conversa registrado nos cortes.",
  "Mais uma parte da conversa ficou registrada.",
  "Um corte desse assunto ficou salvo.",
  "Novo corte relacionado à conversa.",
  "Momento de conversa salvo nos cortes."
 ],
 "funny": [
  "Um momento de humor ficou registrado.",
  "Saiu um corte de humor!",
  "Novo trecho de humor registrado.",
  "Um momento engraçado foi registrado em corte.",
  "Mais um destaque de humor ficou salvo.",
  "Um trecho de humor está nos cortes.",
  "Novo corte relacionado ao humor.",
  "Esse momento de humor ficou em vídeo.",
  "Trecho de humor salvo nos cortes.",
  "Um destaque engraçado ficou registrado."
 ],
 "surprise": [
  "Um momento de surpresa ficou registrado.",
  "Novo corte de um momento inesperado.",
  "Um trecho inesperado ficou salvo em corte.",
  "Saiu um corte relacionado a uma surpresa.",
  "Mais um momento de surpresa registrado.",
  "Um destaque inesperado ficou registrado.",
  "Trecho de surpresa salvo nos cortes.",
  "Novo destaque de um momento inesperado.",
  "Um momento inesperado ficou em vídeo.",
  "Corte de surpresa registrado."
 ],
 "goal": [
  "Novo corte relacionado a um gol!",
  "Um momento de gol ficou registrado.",
  "Trecho de gol salvo nos cortes.",
  "Saiu um corte desse momento de gol.",
  "Mais um destaque de gol registrado.",
  "Novo trecho relacionado ao gol.",
  "Momento de gol registrado em vídeo.",
  "Um corte de gol ficou salvo.",
  "Destaque de gol salvo em corte.",
  "Novo registro do momento de gol."
 ],
 "music": [
  "Novo trecho musical registrado.",
  "Saiu um corte de música!",
  "Momento musical salvo nos cortes.",
  "Um trecho de música ficou registrado.",
  "Mais um destaque musical registrado.",
  "Novo corte relacionado à música.",
  "Trecho musical ficou salvo em corte.",
  "Um momento de música ficou em vídeo.",
  "Destaque musical salvo em corte.",
  "Um registro de música entrou nos cortes."
 ]
}
PHRASES={key:tuple('🤖 '+text for text in rows) for key,rows in PHRASES.items()}
SAFE=frozenset(text for rows in PHRASES.values() for text in rows)
assert len(SAFE)==100 and all(len(rows)==10 for rows in PHRASES.values())
CATEGORY_BY_TEXT={text:key for key,rows in PHRASES.items() for text in rows}
def phrase(category,key):
 rows=PHRASES[category]
 return rows[int.from_bytes(hashlib.sha256(str(key).encode()).digest()[:4],'big')%len(rows)]
def category_for(title):
 title=str(title or '').casefold()
 for cat,pattern in (
  ('goal',r'\b(gol|golaço|gols|golaços)\b'),
  ('music',r'\b(música|musica|cantando|canção|cancao)\b'),
  ('funny',r'\b(piadas?|risadas?|engraçad[oa]s?|humor)\b'),
  ('surprise',r'\b(surpresas?|inesperad[oa]s?)\b'),
  ('game',r'\b(jogada|partida|jogo|gameplay)\b'),
  ('reaction',r'\b(react|reação|reage|reagindo)\b'),
  ('talk',r'\b(conversa|debate|fala|explica)\b'),
 ):
  if re.search(pattern,title):return cat
 return None
