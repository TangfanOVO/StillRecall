"""Fictional messages. Validate the boundary, not a model's language skills."""
import json
import unittest
from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path

from stillrecall import batching, intake, introductions, self_evidence, workflow
from stillrecall.store import MemoryStore
from tests.test_self_evidence import preference, Agree

SID = 'intake-source:turn-0001'


class WithProof(Agree):
    def __init__(self, rows, proofs):
        super().__init__(rows)
        self.proofs = proofs

    def generate(self, system, user):
        result = json.loads(super().generate(system, user))
        if 'reviews' in result:
            assert 'self_quotes' in system
            self.review = json.loads(user)
            for row in result['reviews']:
                if row['key'] in self.proofs:
                    row['self_quotes'] = self.proofs[row['key']]
        return json.dumps(result)


def room(path):
    db = MemoryStore(path)
    db.create_scope('room', 'account')
    db.add_entity('owner', 'room', '小禾')
    db.add_entity('peer', 'room', '小满', 'companion')
    return db


def envelope(text):
    return dict(message_id='turn-0001', speaker_id='owner', role='user', text=text,
                occurred_at='2026-02-01', domain='reality')


class Review(unittest.TestCase):
    def write(self, text, rows, proofs):
        with TemporaryDirectory() as d:
            path = Path(d) / 'test.sqlite'
            db = room(path)
            try:
                workflow.receive(db, 'room', envelope(text), turn_id='turn-0001', user_id='owner',
                                 companion_id='peer', expected_revision=db.revision('room'))
                reviewer = WithProof(rows, proofs)
                result = batching.run_once(db, 'room', lambda: reviewer)
                self.assertEqual('completed', result['status'])
                self.assertEqual('idle', batching.run_once(db, 'room', lambda: reviewer)['status'])
                self.assertLessEqual(len(reviewer.calls), 2)
            finally:
                db.close()
            db = MemoryStore(path)
            try:
                self.assertEqual(text, db.get_source('room', SID)['text'])
                return {c['payload']['object']: c['assertion'] for c in db.eligible_claims('room')}
            finally:
                db.close()

    def test_attribution_survives_unconditional_approval(self):
        for subject in ('小顾', '邻座那位', '我朋友', '她', '我妹妹也'):
            text = subject + '喜欢冰豆花，我偏爱热藕粉。'
            with self.subTest(text=text):
                rows = [preference('cold', '冰豆花', text), preference('warm', '热藕粉', text, '偏爱')]
                proofs = {'cold': [subject + '喜欢冰豆花'], 'warm': ['我偏爱热藕粉。']}
                self.assertEqual({'热藕粉': '我偏爱热藕粉。'}, self.write(text, rows, proofs))

    def test_clipping_another_subject_cannot_create_self_evidence(self):
        text = '小顾喜欢冰豆花，也喜欢酸梅汤。我喜欢清茶。'
        rows = [preference('a', '冰豆花', '喜欢冰豆花'), preference('b', '酸梅汤', text),
                preference('c', '清茶', text)]
        self.assertEqual({'清茶': '我喜欢清茶。'}, self.write(text, rows,
                         {'a': ['喜欢冰豆花'], 'b': ['也喜欢酸梅汤'], 'c': ['我喜欢清茶']}))

    def test_an_omitted_subject_or_object_cannot_borrow_evidence(self):
        for text, obj in [('小顾喜欢冰豆花也喜欢热藕粉。', '热藕粉'),
                          ('我喜欢草莓酱但不喜欢草莓和樱桃。', '樱桃'),
                          ('你说我喜欢草莓酱？对呀，我喜欢！', '草莓')]:
            with self.subTest(text=text):
                self.assertEqual({}, self.write(text, [preference('v', obj, text)], {'v': [text]}))

    def test_whole_object_and_direction(self):
        text = '我喜欢草莓酱，不喜欢草莓。'
        rows = [preference('jam', '草莓酱', text), preference('wrong', '草莓', text),
                preference('fruit', '草莓', text, '不喜欢')]
        self.assertEqual({'草莓酱': '我喜欢草莓酱', '草莓': '不喜欢草莓。'},
                         self.write(text, rows, {'jam': ['我喜欢草莓酱'],
                                    'wrong': ['我喜欢草莓酱'], 'fruit': ['不喜欢草莓。']}))
        for proof in ('我喜欢草莓酱', '我喜欢草莓'):
            self.assertEqual({}, self.write(text, rows[1:2], {'wrong': [proof]}))

    def test_substrings_are_not_separate_objects(self):
        for obj, short in [('柚子茶', '柚子'), ('柚子茶', '茶'), ('无糖豆浆', '豆浆'),
                           ('草莓酱', '莓'), ('爱尔兰音乐', '爱尔兰')]:
            text = '我喜欢' + obj + '。'
            with self.subTest(text=text):
                rows = [preference('bad', short, text), preference('ok', obj, text)]
                self.assertEqual({obj: text}, self.write(text, rows, {'bad': [text], 'ok': [text]}))

    def test_marker_inside_object_and_independent_items(self):
        for obj in ('爱尔兰音乐', '爱情小说', '可爱的小狗', '我喜欢的歌'):
            with self.subTest(obj=obj):
                text = '我喜欢' + obj + '。我喜欢钢琴曲。'
                rows = [preference('a', obj, text), preference('b', '钢琴曲', text)]
                clause = '我喜欢' + obj + '。'
                self.assertEqual({obj: clause, '钢琴曲': '我喜欢钢琴曲。'},
                                 self.write(text, rows, {'a': [clause], 'b': ['我喜欢钢琴曲。']}))

    def test_fronted_item_keeps_the_previous_subject(self):
        for subject, expected in [('我', {'划船': '划船也喜欢。'}), ('小满', {})]:
            text = subject + '喜欢散步，划船也喜欢。'
            with self.subTest(text=text):
                self.assertEqual(expected, self.write(text, [preference('v', '划船', text)],
                                                     {'v': ['划船也喜欢。']}))

    def test_joint_and_separate_objects(self):
        for text, objs in [('我和邻居都喜欢种薄荷。', ['种薄荷']),
                           ('我喜欢草莓和草莓酱。', ['草莓', '草莓酱']),
                           ('我喜欢爱尔兰音乐和钢琴曲。', ['爱尔兰音乐', '钢琴曲']),
                           ('画画和做陶器我都喜欢。', ['画画', '做陶器']),
                           ('骑车我确实喜欢。', ['骑车']),
                           ('我对骑车很喜欢。', ['骑车']),
                           ('我喜欢的是骑车呀。', ['骑车'])]:
            with self.subTest(text=text):
                rows = [preference('v'+str(i), v, text) for i,v in enumerate(objs)]
                self.assertCountEqual(objs, self.write(text, rows, {r['key']: [text] for r in rows}))

    def test_reaffirmation_keeps_the_original_words(self):
        for text in ('老实说，我喜欢划船。', '我说过我喜欢划船。', '我喜欢划船，真的。',
                     '我都说了一百遍我喜欢划船了！', '我不是说过我喜欢划船吗？'):
            with self.subTest(text=text):
                actual = self.write(text, [preference('boat', '划船', text)], {'boat': ['我喜欢划船']})
                self.assertIn('我喜欢划船', actual['划船'])
                self.assertIn(actual['划船'], text)

    def test_unsupported_sibling_and_cropped_proof(self):
        text = '我假装喜欢写诗，其实我喜欢唱歌。'
        rows = [preference('a', '写诗', text), preference('b', '唱歌', text)]
        self.assertEqual({'唱歌': '其实我喜欢唱歌。'},
                         self.write(text, rows, {'a': [], 'b': ['我喜欢唱歌']}))

    def test_legacy_approval_cannot_confirm_an_indirect_preference(self):
        for text in ('我朋友喜欢写诗。', '要是我喜欢写诗，早就写完了。', '我喜欢写诗才怪。', '小满说，我喜欢写诗。'):
            with self.subTest(text=text):
                self.assertEqual({}, self.write(text, [preference('a', '写诗', text)], {}))

    def test_proof_cannot_move_to_a_different_object(self):
        text = '我喜欢划船，我也喜欢爬山。'
        rows = [preference('boat', '划船', text), preference('hill', '爬山', text)]
        proofs = {'boat': ['我也喜欢爬山。'], 'hill': ['我也喜欢爬山。']}
        self.assertEqual({'爬山': '我也喜欢爬山。'}, self.write(text, rows, proofs))

    def test_ellipsis_requires_both_halves(self):
        text = '你说我喜欢划船？对呀，我喜欢！'
        for evidence, expected in ((text, {'划船': text}), ('我喜欢！', {})):
            self.assertEqual(expected, self.write(text, [preference('a', '划船', text)], {'a': [evidence]}))

    def test_host_checks_every_approval(self):
        text = '我喜欢爬山。'
        sources = {SID: envelope(text)}
        proposal = preference('a', '爬山', text)
        for change, proof, ok in (({}, text, True), ({'subject_id': 'peer'}, text, False),
                                  ({}, '我喜欢爬山！', False), ({'object': '划船'}, text, False),
                                  ({'predicate': '不喜欢'}, text, False), ({}, '爬山', False)):
            with self.subTest(change=change, proof=proof):
                c = deepcopy(proposal)
                c['payload'].update(change)
                self.assertEqual(ok, self_evidence.copied(c, sources, None, 'room', [proof]))

    def test_inverted_and_negated_likes(self):
        for text, obj, pred in [('我不喜欢爬山。', '爬山', '喜欢'), ('我不讨厌爬山。', '爬山', '讨厌'),
                                ('小满喜欢我。', '小满', '喜欢')]:
            with self.subTest(text=text):
                self.assertEqual({}, self.write(text, [preference('a', obj, text, pred)], {'a': [text]}))

    def test_previous_turn_is_context_only(self):
        t = '我喜欢划船。'
        prev = dict(envelope('我喜欢写诗。'), role='assistant', speaker_id='peer', session_id='one')
        c = preference('a', '划船', t)
        for session, link in [('one', 'prev'), ('two', None)]:
            sources = {'prev': prev, SID: dict(envelope(t), session_id=session)}
            checks = self_evidence.checklist([c], sources, None, 'room')
            self.assertEqual(link, checks['a']['messages'][0]['previous'])
            self.assertFalse(self_evidence.copied(c, sources, None, 'room', [prev['text']]))

    def test_bound_third_party_is_separate_from_the_speaker(self):
        text = '小夏喜欢竹编。我喜欢插花。'
        db = room(':memory:')
        self.addCleanup(db.close)
        db.add_entity('friend', 'room', '小夏')
        db.add_source(SID, 'room', 'owner', 'user', text, '2026-02-01')
        sources = {SID: db.get_source('room', SID)}
        friends = introductions.propose(db, 'room', [
            dict(key='who', name='小夏', mode='existing', entity_id='friend',
                 source_id=SID, quote='小夏喜欢竹编。')], sources=sources, user_id='owner',
            known_entities=db.list_entities('room'))
        self.assertEqual('bound', friends[0]['status'])
        other = preference('other', '竹编', '小夏喜欢竹编。')
        other['payload']['subject_id'] = 'friend'
        mine = preference('mine', '插花', '我喜欢插花。')
        deps = {}
        other = introductions.bind_candidate(db, 'room', other, bindings=deps, participants={'owner', 'peer'})
        raw = json.dumps(dict(schema_version=1, issues=[], candidates=[other, mine]))

        def parse(bindings):
            return intake._extract(raw, db, 'room', 'batch', sources, {'owner', 'peer', 'friend'},
                                   identity_bindings=bindings)['candidates']
        self.assertEqual(['mine'], [c['key'] for c in parse({})])
        rows = parse(deps)
        self.assertEqual(['friend', 'owner'], [c['payload']['subject_id'] for c in rows])
        self.assertEqual(deps['other'], rows[0]['_identity_dependencies'])
        self.assertEqual({'mine'}, set(self_evidence.checklist(rows, sources, db, 'room')))

    def test_manual_review_cannot_invent_the_quote(self):
        text = '我说过我喜欢划船。'
        class Reviewer:
            model_id = 'offline'

            def generate(self, system, user):
                request = json.loads(user)
                if request['task'] == 'intake_extract':
                    row = preference('boat', '划船', text)
                    row['source_refs'][0]['source_id'] = request['sources'][0]['source_id']
                    return json.dumps(dict(schema_version=1, candidates=[row], issues=[]))
                assert 'boat' in request['preference_checks']
                return json.dumps(dict(schema_version=1, issues=[], recommendations=[
                    dict(key='boat', decision='approve', reason_codes=['supported'], self_quotes=['我喜欢划船！'])]))

        db = room(':memory:')
        self.addCleanup(db.close)
        batch = intake.extract_and_review(db, 'room', [envelope(text)], batch_id='trial-001',
            expected_revision=db.revision('room'), extractor=Reviewer())
        self.assertEqual('reject', batch['items'][0]['recommendation']['decision'])
        self.assertEqual([], db.eligible_claims('room'))
