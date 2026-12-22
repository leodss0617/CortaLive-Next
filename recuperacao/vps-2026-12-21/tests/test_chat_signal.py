from concurrent.futures import Future
from unittest import TestCase, mock
from pathlib import Path
from core import chat_signal as chat, context_v27 as ctx, render_queue_v28 as queue

FIRST='''
alice: esperando começar
bernardo: tudo certo com vocês
carla: hoje tem jogo
diego: estou assistindo daqui
'''
SECOND=FIRST+'''
luis: Não acredito nessa jogada
amanda: Que virada galera
bia: ganhou no finzinho!
amanda: meu deus essa foi demais
'''
THIRD='''
alice: esperando começar
bernardo: tudo certo com vocês
diego: estou assistindo daqui
luis: Não acredito nessa jogada
amanda: Que virada galera
bia: ganhou no finzinho!
raul: caramba isso foi rápido
copiador: caramba isso foi rápido
nightbot: não acredito no sorteio
bot2: !link no way
troll: https://example.com que isso
emoteiros: KKKKKKKK 😂😂😂
sorteiro: sorteio aqui galera
'''
class ChatSignalTests(TestCase):
    def test_scroll_distinct_organic_and_copypaste_or_spam_not_counted(self):
        self.assertEqual(chat.summarize_frames([FIRST,SECOND,THIRD]),(5,4))
        self.assertIsNone(chat.summarize_frames([FIRST,'placar 12 segundos',THIRD]))
        self.assertEqual(chat.summarize_frames([FIRST,FIRST,FIRST]),(0,0))
        self.assertFalse(any(v for k,v in chat.parse_rows('testador: KKKKKKKKKKKK\nbot: foi incrível').items()))
        mixed=FIRST+'\nspam1: que virada galera\nspam2: que virada galera\nspam3: que virada galera\nspam4: que virada galera'
        self.assertEqual(chat.summarize_frames([FIRST,mixed,mixed]),(4,1))

    def test_relative_burst_needs_baseline_and_resets_across_connections(self):
        tracker=chat.ScreenChat()
        def add(unique,react,session='connection_01'):
            f=Future()
            f.set_result({'right':(unique,react)})
            record={'connection':session}
            tracker.pending.append((f,record,chat.time.monotonic()))
            tracker.collect(session)
            return record
        self.assertNotIn('chat_rank_bonus',add(9,8))
        for v in (1,2,2,1):self.assertNotIn('chat_rank_bonus',add(7,v))
        self.assertLessEqual(add(9,8)['chat_rank_bonus'],4)
        self.assertNotIn('chat_rank_bonus',add(8,8,'reconnect'))
        self.assertEqual(chat.rank_bonus({'chat_rank_bonus':400}),4)
        self.assertEqual(chat.rank_bonus({'chat_rank_bonus':True}),0)

    def test_rank_only_and_floor_is_independent(self):
        a={'connection':'1','score':86}
        b={'connection':'1','score':86,'chat_rank_bonus':3}
        with mock.patch.object(ctx,'quiet_fraction',return_value=.1):
            self.assertEqual(ctx.rank_moment([a,b],1,86,20,45)-ctx.rank_moment([a,b],0,86,20,45),3)
        self.assertFalse(ctx.score_at_least(a['score'],87))
