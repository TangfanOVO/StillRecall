"""Fictional rankings test routing, never a provider's language accuracy."""
import unittest
from unittest.mock import patch
from stillrecall.store import MemoryStore, ValidationError, RevisionConflict
from stillrecall import discovery, semantic_index, workflow
from stillrecall.host_memory import HostMemory

S = 'example'
TEXT = {'kitten':'年糕和芝麻是我养的猫。', 'fur':'年糕是灰色的，芝麻是黄色的。',
        'rice':'年糕好吃。', 'order':'想吃年糕就一起点。', 'nap':'年糕会打呼噜。',
        'visit':'小河带了风筝。', 'night':'晚安。', 'tired':'今天好累。'}


class Rank:
    model_id = 'voyage/rerank-2.5:companion-material-v1'

    def __init__(self, order):
        self.order = order
        self.calls = 0

    def rerank(self, query, docs):
        self.calls += 1
        scores = {name: .56 - i * .01 for i, name in enumerate(self.order)}
        return [dict(id=d['id'],score=scores.get(d['id'].split(':',1)[1],.43)) for d in docs]


class Lookup(unittest.TestCase):
    def setUp(self):
        self.db = db = MemoryStore()
        self.addCleanup(db.close)
        db.create_scope(S, 'u')
        for key,name in [('u','小禾'),('bot','折纸'),('cat','年糕'),('kit','芝麻')]:
            db.add_entity(key,S,name)
        for k,text in TEXT.items():
            db.add_source(k,S,'u','user',text,'2025-01-02')
        self.rank = Rank([])
        self.host = HostMemory(db,S,session_id='s',user_id='u',companion_id='bot',reranker=self.rank)
        self.turns = 0

    def turn(self, q):
        self.turns += 1
        t=self.host.stage(dict(message_id='q'+str(self.turns),speaker_id='u',role='user',
            text=q,occurred_at='2026-02-05T00:00:00Z',domain='reality'))['turn_id']
        self.host.decide(t,storage='ephemeral',allow_recall=True)
        return t

    def test_both_modes(self):
        for q,order in [('年糕和芝麻是谁？',['kitten','fur']),('想吃年糕。',['rice','order']),
                        ('年糕打呼噜，我也想吃年糕。',['nap','rice']),('年糕呢？',['rice','nap']),
                        ('小河带了什么？',['visit']),('晚安。',['night']),('好累。',['tired']),
                        ('南极冰川呢？',[])]:
            with self.subTest(q=q):
                self.rank.order=order
                t=self.turn(q)
                before=self.rank.calls
                p=self.host.suggest(t)
                self.assertEqual(p['source_hooks'],[])
                a=self.host.suggest(t,recall_mode='lookup',homonyms=['年糕','芝麻'])
                ids=[r['id'] for r in a['source_hooks']]
                self.assertEqual(ids,order)
                r=self.host.read(t,source_ids=ids)
                self.assertEqual(list(r['sources']),order)
                for sid,source in r['sources'].items():
                    self.assertEqual(source['text'],TEXT[sid])
                    if '年糕' in TEXT[sid]:
                        self.assertIs(source['literal_match']['identity_confirmed'],False)
                    else:self.assertNotIn('literal_match',source)
                self.assertEqual(self.host.suggest(t,recall_mode='proactive')['source_hooks'],[])
                self.assertEqual(self.rank.calls-before, int(bool(order)))

    def test_role_bound_claim_and_original_stay_locked(self):
        db=self.db
        db.add_claim(dict(id='catcard',scope_id=S,kind='fact',assertion=TEXT['nap'],
            payload=dict(subject_id='cat',predicate='习惯',object='打呼噜'),
            source_refs=[dict(source_id='nap',quote=TEXT['nap'])]))
        db.publish_claim(S,'catcard',db.revision(S),'fictional example')
        t=self.turn('年糕会打呼噜吗？我想吃年糕。')
        self.rank.order=['catcard','nap','rice']
        a=self.host.suggest(t,recall_mode='lookup',lookup_limit=6,homonyms=['年糕'])
        self.assertIn('catcard',a['readable']['claim_ids'])
        r=self.host.read(t,claim_ids=['catcard'],source_ids=['nap','rice'])
        self.assertFalse(r['evidence'])
        self.assertEqual(list(r['sources']),['rice'])
        self.assertEqual({e['id'] for e in r['rejected']},{'catcard','nap'})

    def test_disallow_implicit_or_ambiguous_person_grant(self):
        self.rank.order=['rice','order']
        for i,(q,terms) in enumerate([('年糕呢？',[]),('她爱吃年糕吗？',['年糕']),('年糕呢？',['年糕'])]):
            if i==2:self.db.add_entity('second',S,'年糕')
            t=self.turn(q)
            a=self.host.suggest(t,recall_mode='lookup',homonyms=terms)
            self.assertIn('rice',a['readable']['source_ids'])
            self.assertFalse(self.host.read(t,source_ids=['rice'])['sources'])

    def test_old_policy_unreadable_source_and_changed_revision(self):
        db=self.db
        db.delete_source(S,'rice',db.revision(S))
        db.add_source('story',S,'u','user','年糕住在月亮上。','2025-01-01',domain='dream')
        t=self.turn('想吃年糕。')
        for mode in ('lookup','proactive'):
            a=self.host.suggest(t,recall_mode=mode,lookup_limit=6)
            self.assertFalse({'story','rice'} & set(a['readable']['source_ids']))
            with self.assertRaises(ValidationError):self.host.read(t,source_ids=['story'])
        self.host.suggest(t,recall_mode='lookup',lookup_limit=6,homonyms=['年糕'])
        db.delete_source(S,'order',db.revision(S))
        with self.assertRaises(RevisionConflict):self.host.read(t,source_ids=['order'])

    def test_no_reranker_error_or_empty_uses_local_order(self):
        self.host.reranker=None
        def lookup():
            a=self.host.suggest(self.turn('想吃年糕。'),recall_mode='lookup')
            return [x['id'] for x in a['source_hooks']]
        order=lookup()
        self.assertTrue(order)
        for fault in (TimeoutError(),RuntimeError(),[],[dict(id='forged',score=1)]):
            self.host.reranker=self.rank
            with patch.object(self.rank,'rerank',side_effect=[fault]) as run:
                self.assertEqual(lookup(),order)
                self.assertEqual(run.call_count,1)

    def test_no_threshold_even_at_zero_and_no_invalid_mode(self):
        t=self.turn('年糕呢？')
        for opts in (dict(recall_mode='other'),dict(lookup_limit=7),dict(lookup_limit=True),dict(homonyms=['年糕'])):
            with self.assertRaises(ValidationError):self.host.suggest(t,**opts)
        self.assertEqual(self.rank.calls,0)
        def zero(q,docs):
            return [dict(id=d['id'],score=0) for d in docs]
        with patch.object(self.rank,'rerank',side_effect=zero):
            p=self.host.suggest(t,recall_mode='lookup',lookup_limit=1)
            self.assertEqual(len(p['source_hooks']),1)
            self.assertEqual(p['search_coverage']['ranking']['admission']['status'],'order_only')

    def test_embeddings_reused_but_not_permissions(self):
        class Model:
            model_id='test'
            dimensions=2
            def embed(self,texts):return [[1,0] for t in texts]
        self.assertEqual(semantic_index.run_once(self.db,S,Model,include_sources=True)['indexed'],len(TEXT))
        with patch.object(semantic_index,'source_embedding',side_effect=AssertionError('loaded old vector')):
            self.assertEqual(semantic_index.run_once(self.db,S,Model,include_sources=True)['calls'],0)
            self.db.add_source('other',S,'u','user','年糕又睡着了。','2025-01-01')
            self.assertEqual(semantic_index.run_once(self.db,S,Model,include_sources=True)['indexed'],1)
        self.db.delete_source(S,'other',self.db.revision(S))
        self.assertIsNone(semantic_index.source_view(self.db,S,'other'))

    def test_missing_vector_keeps_literal_slot(self):
        class Model:
            model_id='synthetic'
            dimensions=2
            def embed(self,texts):return [[1,0] for t in texts]
        semantic_index.run_once(self.db,S,Model,include_sources=True)
        self.db.add_source('late',S,'u','user','年糕放在小碟里。','2024-01-01')
        raw=discovery.sources(self.db,S,'年糕',vector=[1,0],model_id='synthetic',limit=3,
                              literal_terms=['年糕'],lookup=True)
        self.assertIn('late',[r['id'] for r in raw['items']])


    def test_archived_quiet_and_other_scopes(self):
        db=self.db
        db.create_scope('apart','x')
        db.add_entity('x','apart','小叶')
        db.add_source('apart','apart','x','user','年糕只写进另一个房间。','2025-01-02')
        for key,flag in [('rice','archived'),('order','no_proactive')]:
            db.add_claim(dict(id=key,scope_id=S,kind='fact',assertion=TEXT[key],
                payload=dict(subject_id='u',predicate='食物',object='年糕'),
                source_refs=[dict(source_id=key,quote=TEXT[key])]))
            db.publish_claim(S,key,db.revision(S),'fictional')
            db.set_policy(S,key,expected_revision=db.revision(S),**{flag:True})
        self.rank.order=['rice','order','apart']
        t=self.turn('想吃年糕。')
        for opts in ({},dict(recall_mode='lookup',lookup_limit=6,homonyms=['年糕'])):
            p=self.host.suggest(t,**opts)
            self.assertFalse({'apart','order','rice'} & set(p['readable']['source_ids']))
            for sid in ('apart','order','rice'):
                with self.assertRaises(ValidationError):self.host.read(t,source_ids=[sid])
            self.assertNotIn('rice',[x['id'] for x in p['hooks']])
            self.assertNotIn('order',[x['id'] for x in p['hooks']])

    def test_no_model_or_ranking_before_host_permission(self):
        t=self.host.stage(dict(message_id='hold',speaker_id='u',role='user',
            text='年糕呢？',occurred_at='2026-02-05T00:00:00Z',domain='reality'))['turn_id']
        opts=dict(recall_mode='lookup',homonyms=['年糕'])
        self.assertEqual(self.host.suggest(t,**opts)['status'],'policy_pending')
        self.host.decide(t,storage='ephemeral',allow_recall=False)
        self.assertEqual(self.host.suggest(t,**opts)['status'],'recall_disabled')
        self.assertEqual(self.rank.calls,0)

    def test_recheck_legacy_title_does_not_release_an_unoffered_word(self):
        t=self.turn('年糕好吃。')
        self.rank.order=['rice']
        p=self.host.suggest(t,recall_mode='lookup',homonyms=['年糕'],lookup_limit=1)
        self.assertEqual(len(p['source_hooks']),1)
        self.assertNotIn('order',p['readable']['source_ids'])
        with self.assertRaises(ValidationError):self.host.read(t,source_ids=['order'])
        self.host.read(t,source_ids=['rice'])
        self.assertIn('literal_match',str(self.host.answer_materials(t)))



    def card(self,sid,who,quiet=False):
        text=self.db.get_source(S,sid)['text']
        cid='card-'+sid
        self.db.add_claim(dict(id=cid,scope_id=S,kind='fact',assertion=text,
            payload=dict(subject_id=who,predicate='提到',object=text),
            source_refs=[dict(source_id=sid,quote=text)]))
        self.db.publish_claim(S,cid,self.db.revision(S),'fictional')
        if quiet:self.db.set_policy(S,cid,expected_revision=self.db.revision(S),no_proactive=True)
        return cid

    def test_calling_both_participants_keeps_only_literal_ambiguity(self):
        self.db.add_source('hello',S,'u','user','折纸，小禾也想吃年糕。','2025-01-03')
        self.rank.order=['hello']
        t=self.turn('想吃年糕。')
        self.host.suggest(t,recall_mode='lookup',homonyms=['年糕'],lookup_limit=1)
        item=self.host.read(t,source_ids=['hello'])['sources']['hello']
        self.assertEqual(item['literal_match']['words'],['年糕'])
        self.assertIs(item['literal_match']['identity_confirmed'],False)

    def test_third_party_and_shared_vocative_remain_gated(self):
        self.db.add_entity('friend',S,'山竹')
        self.db.add_entity('other',S,'折纸')
        for sid,name in [('friend','山竹'),('shared','折纸')]:
            self.db.add_source(sid,S,'u','user',name+'说年糕好吃。','2025-01-03')
            self.rank.order=[sid]
            t=self.turn('年糕好吃吗？')
            self.host.suggest(t,recall_mode='lookup',homonyms=['年糕'],lookup_limit=6)
            self.assertFalse(self.host.read(t,source_ids=[sid])['sources'])

    def test_lookup_reserves_room_for_readable_literal(self):
        ids=[self.card(sid,'cat') for sid in ('nap','fur')]
        self.rank.order=ids+['nap','fur','rice']
        t=self.turn('年糕呢？')
        for cap in (1,2):
            p=self.host.suggest(t,recall_mode='lookup',lookup_limit=cap,homonyms=['年糕'])
            self.assertLessEqual(len(p['source_hooks'])+len(p['hooks']),cap)
            self.assertIn('rice',[r['id'] for r in p['source_hooks']])
            self.assertIn('rice',self.host.read(t,source_ids=['rice'])['sources'])
        self.assertEqual(self.rank.calls,1)

    def test_quiet_hints_use_no_ordinary_slots(self):
        self.rank.order=[self.card(sid,'u',True) for sid in ('nap','fur')]+['rice','order']
        t=self.turn('年糕呢？')
        p=self.host.suggest(t,recall_mode='lookup',homonyms=['年糕'])
        self.assertEqual([r['id'] for r in p['source_hooks']],['rice','order'])
        self.assertFalse(set(p['readable']['source_ids'])&{'nap','fur'})
        self.assertFalse(p['hooks'])

    def test_identical_words_group_visible_rows_only_and_keep_one_origin(self):
        for i in range(1,6):
            self.db.add_source('n'+str(i),S,'u','user','晚安。','2025-01-0'+str(i))
        self.db.delete_source(S,'n4',self.db.revision(S))
        quiet=self.card('n5','u',True)
        self.db.add_source('reply',S,'bot','assistant','晚安。','2025-01-06')
        self.db.add_source('other',S,'u','user','晚安？','2025-01-07')
        self.rank.order=['n3','n1','n2','night','reply','other',quiet]
        t=self.turn('晚安')
        p=self.host.suggest(t,recall_mode='lookup',lookup_limit=3)
        self.assertEqual([(r['id'],r.get('occurrence_count')) for r in p['source_hooks']],
                         [('n3',4),('reply',None),('other',None)])
        self.assertNotIn('n1',p['readable']['source_ids'])
        self.assertEqual(self.host.read(t,source_ids=['n3'])['sources']['n3']['occurred_at'][:10],'2025-01-03')
        self.assertFalse(self.host.suggest(t)['source_hooks'])
        self.assertEqual(self.rank.calls,1)

    def test_lookup_local_order_collapses_repetitions(self):
        self.host.reranker=None
        for i in range(4):
            self.db.add_source('r'+str(i),S,'u','user','晚安。','2025-01-03')
        self.db.add_source('wind',S,'u','user','晚安之前听风。','2025-01-04')
        t=self.turn('晚安')
        p=self.host.suggest(t,recall_mode='lookup')
        self.assertEqual(len(p['source_hooks']),2)
        self.assertIn('wind',[r['id'] for r in p['source_hooks']])
        self.assertIn(5,[r.get('occurrence_count') for r in p['source_hooks']])
