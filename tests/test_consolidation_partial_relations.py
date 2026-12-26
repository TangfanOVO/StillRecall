"""Next-candidate host quarantine tests; no model semantics or gold is simulated as proof."""
from copy import deepcopy
import json
import unittest

from stillrecall.consolidation import propose, decide
from stillrecall.intake import extract_and_review
from stillrecall.store import MemoryStore, RevisionConflict, ValidationError


class PartialRelationsTests(unittest.TestCase):
    def setUp(self):
        self.s=MemoryStore();self.s.create_scope('room','synthetic')
        for eid in ('u','a','b','ai'):self.s.add_entity(eid,'room',eid)
        text='甲把蓝托盘放到了窗边。'
        self.s.add_source('old-source','room','u','user',text,'2026-01-01')
        self.s.add_claim({'id':'old','scope_id':'room','kind':'event','assertion':text,
            'payload':{'actor_id':'a','patient_id':'u','action':'把蓝托盘放到窗边'},
            'valid_from':'2026-01-01','source_refs':[{'source_id':'old-source','quote':text}]})
        self.s.publish_claim('room','old',self.s.revision('room'),'synthetic source review')
    def tearDown(self):self.s.close()
    def run_case(self, *, fault='roles', broken=None, only_bad=False, correct_old=False, on_review=None,
                 invalid_relation='corroboration', review_fault=None):
        text='我说的是乙把蓝托盘放到了窗边。另一次我看见甲把红托盘放到了架上。'
        if fault=='kind':
            first={'kind':'fact','payload':{'subject_id':'u','predicate':'转述内容','object':'乙把蓝托盘放到窗边'}}
        else:
            first={'kind':'event','payload':{'actor_id':'b' if fault=='roles' else 'a','patient_id':'u','action':'把蓝托盘放到窗边'}}
        rows=[dict(first,domain='dream' if fault=='domain' else 'reality')]
        if not only_bad:rows.append({'kind':'event','domain':'reality','payload':{'actor_id':'a','patient_id':'u','action':'把红托盘放到架上'}})
        class Fixture:
            model_id='synthetic/fixed-intake'
            def generate(inner,system,user):
                req=json.loads(user)
                if req['task']=='intake_extract':
                    sid=req['sources'][0]['source_id']
                    return json.dumps({'schema_version':1,'candidates':[{'key':'c'+str(i+1),'basis':'direct',**r,
                        'source_refs':[{'source_id':sid,'quote':text}]} for i,r in enumerate(rows)],'issues':[]})
                return json.dumps({'schema_version':1,'recommendations':[{'key':c['key'],'decision':'approve','reason_codes':['supported']} for c in req['candidates']],'issues':[]})
        self.batch=extract_and_review(self.s,'room',[{'message_id':'new-source','speaker_id':'u','role':'user',
            'text':text,'occurred_at':'2026-02-01','domain':'reality'}],batch_id='batch-review',
            expected_revision=self.s.revision('room'),extractor=Fixture())
        self.assertEqual('ready',self.batch['status'])
        class Model:
            model_id='synthetic/relation-contract'
            def __init__(inner):inner.calls=[];inner.original=None
            def generate(inner,system,user):
                req=json.loads(user);inner.calls.append(req)
                if req['task']=='consolidation_propose':
                    if broken=='cannot':return json.dumps({'schema_version':1,'error':'cannot_propose'})
                    old=req['existing'][0];proposals=[]
                    for i,new in enumerate(req['incoming']):
                        bound=i==0 or correct_old
                        refs=[{'claim_id':c['id'],'source_id':c['source_refs'][0]['source_id'],'quote':c['source_refs'][0]['quote']}
                              for c in ([new,old] if bound else [new])]
                        proposals.append({'incoming_id':new['id'],'old_id':old['id'] if bound else None,
                            'relation':invalid_relation if i==0 else 'correction' if correct_old else 'coexist','evidence_refs':refs})
                    if broken=='missing':proposals.pop()
                    elif broken=='duplicate':proposals[-1]=deepcopy(proposals[0])
                    elif broken=='unknown_old':proposals[0]['old_id']='another-scope-or-window'
                    elif broken=='quote':proposals[0]['evidence_refs'][0]['quote']='not a source quote'
                    inner.original=deepcopy(proposals)
                    return json.dumps({'schema_version':1,'proposals':proposals})
                if on_review:on_review()
                if review_fault=='cannot':return json.dumps({'schema_version':1,'error':'cannot_review'})
                recommendations=[{'proposal_id':p['proposal_id'],'decision':'approve','reason_codes':['supported']}
                                 for p in req['proposals']]
                if review_fault=='reintroduce':recommendations.append({'proposal_id':'p1','decision':'approve','reason_codes':['supported']})
                return json.dumps({'schema_version':1,'recommendations':recommendations})
        self.model=Model()
        return propose(self.s,'room','batch-review',run_id='review-partial',expected_revision=self.s.revision('room'),proposer=self.model)
    def apply(self, decisions):
        return decide(self.s,'room','review-partial',expected_revision=self.s.revision('room'),decisions=decisions,
                      review_note='Explicit synthetic decision after source review')

    def test_roles_kind_and_domain_failures_are_local_pending_with_exact_original_receipt(self):
        for fault,reason in [('roles','relation_crosses_canonical_roles'),('kind','relation_crosses_kind_or_domain'),
                             ('domain','relation_crosses_kind_or_domain')]:
            with self.subTest(fault=fault):
                self.s.close();self.setUp();run=self.run_case(fault=fault)
                self.assertEqual('ready',run['status']);self.assertEqual(2,len(run['proposals']))
                bad,good=run['proposals']
                self.assertEqual(self.model.original[0],bad['original_model_proposal'])
                self.assertEqual('uncertain',bad['relation']);self.assertEqual(reason,bad['application_blocked_reason'])
                self.assertEqual('needs_review',bad['recommendation']['decision'])
                self.assertEqual('quarantined_pending_review',bad['host_validation']['disposition'])
                self.assertEqual('approve',good['recommendation']['decision'])
                self.assertEqual(['p2'],[p['proposal_id'] for p in self.model.calls[1]['proposals']])
                self.assertEqual({'consolidation_propose':1,'consolidation_review':1},run['diagnostics']['stage_calls'])
                self.assertEqual(0,sum(run['diagnostics']['format_retries'].values()))
                before=self.s.export_scope('room')
                with self.assertRaises(ValidationError):self.apply([{'proposal_id':'p2','action':'apply'},{'proposal_id':'p1','action':'apply'}])
                self.assertEqual(before,self.s.export_scope('room'))
                result=self.apply([{'proposal_id':'p2','action':'apply'}])
                self.assertEqual('ready',result['status']);self.assertNotIn('p1',result['decisions'])
                self.assertEqual('candidate',self.s.get_claim('room',bad['incoming_id'])['status'])
                self.assertEqual('published',self.s.get_claim('room',good['incoming_id'])['status'])
                self.assertEqual('published',self.s.get_claim('room','old')['status'])

    def test_all_quarantined_has_no_fake_independent_review_and_no_apply(self):
        run=self.run_case(only_bad=True)
        self.assertEqual('ready',run['status'])
        self.assertEqual('no_independently_reviewable_proposals',run['diagnostics']['review_skipped'])
        self.assertEqual(0,run['diagnostics']['stage_calls']['consolidation_review'])
        with self.assertRaises(ValidationError):self.apply([{'proposal_id':'p1','action':'apply'}])

    def test_duplicate_does_not_launder_a_different_actor_into_one_event(self):
        run=self.run_case(invalid_relation='duplicate')
        self.assertEqual('duplicate',run['proposals'][0]['original_model_proposal']['relation'])
        self.assertEqual('relation_crosses_canonical_roles',run['proposals'][0]['application_blocked_reason'])
        self.apply([{'proposal_id':'p2','action':'apply'}])
        self.assertEqual('candidate',self.s.get_claim('room',run['proposals'][0]['incoming_id'])['status'])

    def test_review_cannot_reintroduce_quarantined_ids_or_lose_their_failure_receipts(self):
        for failure in ('reintroduce','cannot'):
            with self.subTest(failure=failure):
                self.s.close();self.setUp();run=self.run_case(review_fault=failure)
                self.assertEqual('verification_error',run['status']);self.assertEqual([],run['proposals'])
                saved=run['diagnostics']['quarantined_model_proposals'][0]
                self.assertEqual(self.model.original[0],saved['proposal'])
                self.assertEqual('relation_crosses_canonical_roles',saved['host_validation']['reason'])
                self.assertEqual(1 if failure=='cannot' else 2,run['diagnostics']['stage_calls']['consolidation_review'])
                with self.assertRaises(ValidationError):self.apply([{'proposal_id':'p2','action':'apply'}])
                self.s.delete_source('room','intake-source:new-source',self.s.revision('room'))
                self.assertNotIn('diagnostics',self.s.get_review_run('room','review-partial'))

    def test_global_protocol_and_source_binding_failures_still_stop_the_entire_batch(self):
        for broken in ('missing','duplicate','unknown_old','quote','cannot'):
            with self.subTest(broken=broken):
                self.s.close();self.setUp();run=self.run_case(broken=broken)
                self.assertEqual('verification_error',run['status']);self.assertEqual([],run['proposals'])
                self.assertEqual(0,run['diagnostics']['stage_calls']['consolidation_review'])
                self.assertEqual(1 if broken=='cannot' else 2,run['diagnostics']['stage_calls']['consolidation_propose'])
                self.assertTrue(all(c['status']=='candidate' for c in self.s.list_claims('room') if c['id']!='old'))

    def test_deleted_source_erases_original_invalid_proposal_and_blocks_valid_subset(self):
        run=self.run_case();self.assertIn('original_model_proposal',run['proposals'][0])
        self.s.delete_source('room','intake-source:new-source',self.s.revision('room'))
        erased=self.s.get_review_run('room','review-partial')
        self.assertEqual('deleted',erased['status']);self.assertNotIn('proposals',erased)
        self.assertNotIn('original_model_proposal',json.dumps(erased))
        with self.assertRaises(ValidationError):self.apply([{'proposal_id':'p2','action':'apply'}])

    def test_revision_change_still_blocks_a_previously_valid_subset(self):
        run=self.run_case()
        self.s.set_policy('room','old',expected_revision=self.s.revision('room'),no_proactive=True)
        with self.assertRaises(RevisionConflict):self.apply([{'proposal_id':'p2','action':'apply'}])
        self.assertEqual('candidate',self.s.get_claim('room',run['proposals'][1]['incoming_id'])['status'])

    def test_source_deletion_during_review_does_not_leave_salvaged_proposals(self):
        run=self.run_case(on_review=lambda:self.s.delete_source('room','intake-source:new-source',self.s.revision('room')))
        self.assertEqual('deleted',run['status']);self.assertNotIn('proposals',run)

    def test_pending_item_can_be_rejected_after_an_own_valid_correction_changes_old(self):
        run=self.run_case(correct_old=True)
        self.apply([{'proposal_id':'p2','action':'apply'}])
        self.assertEqual('retracted',self.s.get_claim('room','old')['status'])
        result=self.apply([{'proposal_id':'p1','action':'reject'}])
        self.assertEqual('decided',result['status'])
        self.assertEqual('retracted',self.s.get_claim('room',run['proposals'][0]['incoming_id'])['status'])

    def test_host_block_flag_cannot_be_overridden_by_a_corrupt_approve_recommendation(self):
        self.run_case()
        with self.s._transaction('room',self.s.revision('room')):
            run=self.s._required_review_run('room','review-partial')
            run['proposals'][0].update(relation='coexist',recommendation={'decision':'approve','reason_codes':['supported']})
            self.s._write_review_run(run)
        with self.assertRaisesRegex(ValidationError,'Host-blocked relation'):
            self.apply([{'proposal_id':'p1','action':'apply'}])


if __name__=='__main__':unittest.main()
