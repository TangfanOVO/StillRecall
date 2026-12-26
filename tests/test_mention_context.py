"""A name can occur twice with different meanings in the very same source."""
import unittest

from stillrecall import host_runner, introductions
from stillrecall.host_memory import HostMemory
from stillrecall.store import MemoryStore, ValidationError


class MentionContext(unittest.TestCase):
    def setUp(self):
        self.db = db = MemoryStore()
        self.addCleanup(db.close)
        db.create_scope('home', 'user')
        for eid, name in [('user', '小禾'), ('bot', '折纸'), ('old', '松饼'), ('friend', '小满')]:
            db.add_entity(eid, 'home', name)
        q = '我喜欢松饼设计的蓝花窗。'
        db.add_source('original', 'home', 'user', 'user', q, '2025-06-15')
        db.add_claim(dict(id='opinion', scope_id='home', kind='stance', basis='direct',
                          domain='reality', assertion=q, payload=dict(holder_id='user',
                          target_id='old', aspect='蓝花窗', polarity='positive'),
                          source_refs=[dict(source_id='original', quote=q)]))
        db.publish_claim('home', 'opinion', db.revision('home'), 'fictional review')
        self.host = HostMemory(db, 'home', session_id='demo', user_id='user', companion_id='bot')
        self.addCleanup(self.host.close)
        self.counter = 0

    def start(self, text, *, persistent=False, directed=False):
        self.counter += 1
        self.t = self.host.stage(dict(message_id=str(self.counter), speaker_id='user', role='user',
            text=text, occurred_at='2026-01-20T12:00:00Z', domain='reality'))['turn_id']
        self.host.decide(self.t, storage='persist' if persistent else 'ephemeral', allow_recall=True)
        self.options = dict(recall_mode='lookup', homonyms=['松饼']) if directed else {}
        packet = self.host.suggest(self.t, **self.options)
        self.source = packet['identity_candidates'][0]['source_id']

    def mention(self, key='who', name='松饼', mode='existing', eid='old', **kw):
        return dict(key=key, mode=mode, entity_id=eid, source_id=self.source,
                    name=name, quote=name, **kw)

    def background(self):
        self.host.suggest(self.t, identity_refs={'old':'@who'}, **self.options)
        return self.host.answer_materials(self.t)['core_background']

    def test_wrong_person_does_not_enter_the_answer(self):
        for text in ('我想吃松饼，配什么酱？', '今天认识一个新同事，也叫松饼。', '你说的是哪个松饼？'):
            for directed in (False, True):
                with self.subTest(text=text, directed=directed):
                    self.start(text, directed=directed)
                    result, = self.host.bind_people(self.t, [self.mention()])
                    self.assertEqual(result['status'], 'unbound')
                    with self.assertRaises(ValidationError):
                        self.background()  # The rejected key grants no access.
                    self.host.suggest(self.t, **self.options)
                    self.assertNotIn('opinion', self.host.answer_materials(self.t)['core_background'])

    def test_reference_cannot_skip_check(self):
        self.start('今天想吃一份松饼。')
        result, = self.host.bind_people(self.t, [self.mention(mode='reference')])
        self.assertEqual(result['status'], 'unbound')

    def test_no_person_written_for_food_but_an_object_can_be_registered(self):
        self.start('我想吃松饼。', persistent=True)
        n = len(self.db.list_entities('home'))
        result, = self.host.bind_people(self.t, [self.mention(mode='new', eid=None)])
        self.assertEqual(result['status'], 'unbound')
        self.assertEqual(len(self.db.list_entities('home')), n)
        self.assertFalse(introductions.records(self.db, 'home'))
        obj, = self.host.bind_people(self.t, [self.mention(mode='new', eid=None, entity_kind='object')])
        self.assertEqual(obj['status'], 'bound')

    def test_new_person_can_be_bound_after_declining_bad_guess(self):
        self.start('今天认识一个新同事，也叫松饼。', persistent=True)
        bad, = self.host.bind_people(self.t, [self.mention()])
        self.assertEqual(bad['status'], 'unbound')
        new, = self.host.bind_people(self.t, [self.mention(mode='new', eid=None)])
        self.assertEqual(new['status'], 'bound')
        self.assertNotEqual(new['entity_id'], 'old')

    def test_same_spelling_different_roles(self):
        text = '想吃松饼，松饼说小满也来。'
        self.start(text)
        a, b = text.index('松饼'), text.rindex('松饼')
        rows = [self.mention('food', start=a, end=a+2), self.mention(start=b, end=b+2),
                self.mention('also', '小满', eid='friend')]
        results = self.host.bind_people(self.t, rows)
        self.assertEqual([r['status'] for r in results], ['unbound', 'bound', 'bound'])
        self.assertIn('opinion', self.background())

    def test_other_clauses_and_possessives_are_preserved(self):
        for text in ('我想吃松饼做的早餐。', '我喝了茶，松饼来了。', '新同事小满到了，松饼也到了。'):
            with self.subTest(text=text):
                self.start(text)
                row, = self.host.bind_people(self.t, [self.mention()])
                self.assertEqual(row['status'], 'bound')
                self.assertIn('opinion', self.background())

    def test_runner_preserves_the_other_person(self):
        self.db.add_entity('food', 'home', '布丁')
        self.start('想吃布丁，松饼一会儿来。')
        seen = {}
        def generate(phase, system, context):
            seen[phase] = context
            self.host.register_request(self.t, phase, system, context, template_version='fixture')
            if phase == 'plan':
                return dict(mentions=[self.mention('meal', '布丁', eid='food'), self.mention()],
                            identity_refs={'food': '@meal', 'old': '@who'})
            return dict(body='好的。')
        result = host_runner.run_turn(self.host, self.t, generate=generate,
            transport=lambda receipt: True, now=lambda: '2026-01-20T12:00:01Z')
        self.assertEqual(result['status'], 'sent')
        self.assertIn('opinion', seen['answer']['memory']['core_background'])
