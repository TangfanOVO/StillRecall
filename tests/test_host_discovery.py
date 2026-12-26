"""Injected vectors/ranks test wiring, never language understanding accuracy."""
import json
import unittest
from unittest.mock import patch

from stillrecall.store import MemoryStore,ValidationError,RevisionConflict
from stillrecall.host_memory import HostMemory
from stillrecall import semantic_index,workflow,raw_corrections,recaps,checkpoints

S='synthetic/discovery-v76';NOW='2026-11-18T00:00:00Z'


class Embedder:
    model_id='synthetic-shared-family';dimensions=2
    def __init__(self,hook=None):self.calls=[];self.hook=hook
    def embed(self,texts):
        self.calls.append(list(texts))
        if self.hook:self.hook()
        return [[1.,0.] if '木印' in t or t=='代称查询' else [0.,1.] for t in texts]


class Reranker:
    model_id='synthetic-ranker'
    def __init__(self,fn=None):self.calls=[];self.fn=fn
    def rerank(self,query,documents):
        self.calls.append((query,documents))
        return self.fn(documents) if self.fn else [{'id':r['id'],'score':1} for r in documents]


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.s=MemoryStore();self.addCleanup(self.s.close)
        self.s.create_scope(S,'fake-owner');self.s.add_entity('u',S,'虚构用户','person');self.s.add_entity('ai',S,'虚构伴侣','companion')
        self.i=0
        p=patch('socket.socket.connect',side_effect=AssertionError('offline only'));p.start();self.addCleanup(p.stop)
        self.host=HostMemory(self.s,S,session_id='discovery',user_id='u',companion_id='ai')

    def source(self,sid='old',text='木印放在青色木匣里。'):
        self.s.add_source(sid,S,'u','user',text,'2020-01-01');return self.s.get_source(S,sid)

    def claim(self,cid='mark',sid='old',obj='青色木匣',predicate='木印收纳'):
        self.s.add_claim(dict(id=cid,scope_id=S,kind='fact',assertion=f'虚构用户的{predicate}是{obj}',
            payload=dict(subject_id='u',predicate=predicate,object=obj),source_refs=[dict(source_id=sid,quote=self.s.get_source(S,sid)['text'])]))
        return self.s.publish_claim(S,cid,self.s.revision(S),'fictional curated fixture')

    def turn(self,text,private=False):
        self.i+=1
        tid=self.host.stage(dict(message_id=f'test-{self.i}',speaker_id='u',role='user',domain='reality',text=text,occurred_at=NOW),private=private)['turn_id']
        self.host.decide(tid,storage='ephemeral' if private else 'persist',allow_recall=True)
        return tid

    def index(self,model=None):
        model=model or Embedder()
        return semantic_index.run_once(self.s,S,lambda:model,include_sources=True),model

    def correct(self,sid='old',quote='青色木匣'):
        proof='更正，木印放在金色柜子里。';tid=self.turn(proof);source=self.s.get_source(S,sid);a=source['text'].index(quote)
        self.host.correct_raw(tid,source_id=sid,source_version=source['version'],start=a,end=a+len(quote),quote=quote,correction_quote=proof)

    def test_old_unextracted_source_found_by_shared_query_vector(self):
        self.source();self.claim();self.source('unrelated','我在练口琴。')
        _,embed=self.index();rank=Reranker();self.host.embedder=embed;self.host.reranker=rank
        tid=self.turn('代称查询');p=self.host.suggest(tid);self.host.suggest(tid)
        self.assertEqual(2,len(embed.calls),'One indexing batch and one query, not one per lane')
        self.assertEqual(1,len(rank.calls),'Same candidate ranking is cached in the turn')
        self.assertIn('mark',{h['id'] for h in p['hooks']});self.assertIn('old',{h['id'] for h in p['source_hooks']})
        result=self.host.read(tid,source_ids=['old']);self.assertIn('青色木匣',result['sources']['old']['text'])
        self.assertEqual('user',result['sources']['old']['role'])

    def test_automatic_age_only_changes_hint_not_discovery(self):
        self.source();self.claim();tid=self.turn('木印收纳这件小事。')
        hook=next(h for h in self.host.suggest(tid)['hooks'] if h['id']=='mark')
        self.assertFalse(hook['attention_hint']['limits_discovery'])
        self.assertIn('old_record_on_demand',hook['attention_hint']['reason_codes'])
        self.host.read(tid,claim_ids=['mark'])

    def test_user_quiet_statement_read_needs_bound_grant_but_no_request_word(self):
        self.source();self.claim();self.s.set_policy(S,'mark',expected_revision=self.s.revision(S),no_proactive=True)
        tid=self.turn('木印收纳是今天的话题。');p=self.host.suggest(tid)
        self.assertIn('mark',{h['id'] for h in p['quiet_hooks']});self.assertNotIn('青色木匣',json.dumps(p,ensure_ascii=False))
        with self.assertRaises(ValidationError):self.host.read(tid,claim_ids=['mark'])
        denied=self.host.read(tid,quiet_reads=[dict(claim_id='mark',request_quote='捏造请求')])
        self.assertEqual('denied',denied['status']);self.assertFalse(denied['evidence'])
        self.assertNotIn('青色木匣',json.dumps(denied,ensure_ascii=False))
        result=self.host.read(tid,quiet_reads=[dict(claim_id='mark',request_quote='木印收纳是今天的话题。')])
        self.assertEqual('青色木匣',result['evidence']['mark']['claim']['payload']['object'])
        receipt=self.host.begin_send(tid,'你之前说木印在青色木匣里。',now=NOW)
        self.host.confirm_send(tid,attempt=receipt['attempt'],delivered=True,now=NOW)
        self.assertIsNone(recaps.generation_source(self.s,S,'assistant-source:'+tid))

    def test_source_index_never_uses_corrected_extraction_view(self):
        self.source(text='木印在青色木匣里。窗台有薄荷。');self.index();self.correct()
        raw=self.s.get_source(S,'old');self.assertEqual(1,raw['version'])
        old=workflow.records(self.s,S,'source_embedding')[0]
        self.assertIsNone(semantic_index.source_embedding(self.s,S,semantic_index.source_view(self.s,S,'old'),Embedder.model_id))
        _,model=self.index()
        self.assertNotIn('青色木匣',json.dumps(model.calls,ensure_ascii=False))
        self.assertIn('薄荷',json.dumps(model.calls,ensure_ascii=False))
        self.assertNotEqual(old['content_digest'],workflow.read(self.s,S,old['id'])['content_digest'])

    def test_inflight_source_correction_discards_old_vector(self):
        self.source(text='木印在青色木匣里。窗台有薄荷。')
        called=[]
        def change():
            if not called:called.append(True);self.correct()
        result,_=self.index(Embedder(change))
        self.assertEqual(1,result['stale']);self.assertFalse(workflow.records(self.s,S,'source_embedding'))

    def test_inflight_source_erasure_never_resurrects_vector_or_task(self):
        self.source()
        result,_=self.index(Embedder(lambda:self.s.delete_source(S,'old',self.s.revision(S))))
        self.assertEqual(1,result['stale']);self.assertFalse(workflow.records(self.s,S,'source_embedding'))
        self.assertEqual('deleted',workflow.records(self.s,S,'embedding_task')[0]['status'])

    def test_source_index_erasure_survives_checkpoint(self):
        self.source();self.index();self.s.delete_source(S,'old',self.s.revision(S));snapshot=checkpoints.capture(self.s,S)
        with MemoryStore() as other:
            checkpoints.restore(other,snapshot,expected_head=checkpoints.head(snapshot))
            self.assertIsNone(semantic_index.source_view(other,S,'old'))
            self.assertNotIn('vector',workflow.records(other,S,'source_embedding')[0])

    def test_missing_index_and_no_match_are_distinct(self):
        self.source();self.host.embedder=Embedder();tid=self.turn('青色木匣')
        coverage=self.host.suggest(tid)['search_coverage'];self.assertEqual('partial',coverage['sources']['index_status'])
        self.assertGreater(coverage['sources']['missing'],0);self.assertFalse(coverage['no_match'])

    def test_empty_reranker_does_not_deliver_literal_only_hit(self):
        self.source();self.host.reranker=Reranker(lambda docs:[]);tid=self.turn('木印收纳')
        p=self.host.suggest(tid);self.assertEqual([],p['source_hooks']);self.assertTrue(p['search_coverage']['no_match'])
        self.assertNotIn('reply',p)

    def test_reranker_failure_falls_back_once_and_reports_it(self):
        self.source();self.host.reranker=Reranker(lambda docs:[dict(id='foreign-source',score=999)])
        tid=self.turn('木印收纳');first=self.host.suggest(tid);second=self.host.suggest(tid)
        self.assertEqual(1,len(self.host.reranker.calls));self.assertEqual('degraded',first['search_coverage']['ranking']['status'])
        self.assertIn('old',{h['id'] for h in second['source_hooks']})

    def test_same_person_different_events_remain_distinct_sources(self):
        self.source('morning','我的木印放在青色木匣里。');self.source('night','我晚上把木印借给社团。')
        tid=self.turn('木印');p=self.host.suggest(tid)
        self.assertTrue({'morning','night'}<={h['id'] for h in p['source_hooks']})
        result=self.host.read(tid,source_ids=['morning'])
        self.assertNotIn('借给社团',json.dumps(result,ensure_ascii=False))

    def test_private_query_and_discovery_do_not_write_any_sql(self):
        self.source();self.index();self.host.embedder=Embedder();self.host.reranker=Reranker()
        before='\n'.join(self.s._db.iterdump());tid=self.turn('代称查询',private=True);self.host.suggest(tid);self.host.read(tid,source_ids=['old'])
        self.assertEqual(before,'\n'.join(self.s._db.iterdump()))

    def test_archived_or_nonreality_source_never_enters_host_candidates(self):
        self.source();self.claim();self.s.set_policy(S,'mark',expected_revision=self.s.revision(S),archived=True)
        tid=self.turn('木印');p=self.host.suggest(tid)
        self.assertNotIn('mark',{h['id'] for h in p['hooks']+p['quiet_hooks']});self.assertNotIn('old',{h['id'] for h in p['source_hooks']})

    def test_end_of_source_catalog_is_not_cut_by_fixed_id_limit(self):
        for n in range(80):self.source(f'filler-{n}','这是不相关的虚构天气。')
        self.source('tail','木印放在青色木匣里。');tid=self.turn('青色木匣');p=self.host.suggest(tid)
        self.assertIn('tail',{h['id'] for h in p['source_hooks']})
