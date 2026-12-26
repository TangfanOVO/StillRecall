"""The coarse copy may only save time. Fictional text, synthetic vectors."""
import json
import os
import random
import tempfile
import unittest
from unittest.mock import patch
from stillrecall import local_lookup, retrieval, semantic_index, vector_inputs, workflow
from stillrecall.store import MemoryStore, ScopeError

S='example';M='synthetic'
WORDS='年糕 芝麻 小河 风筝 好吃 灰色 晚安 下雨 图书馆'.split()


def put(db,key,sid,vector,model=M,**extra):
    """One stored record exactly as the index worker lays it out."""
    row=dict(id=key,kind='source_embedding',status='indexed',source_id=sid,model_id=model,content_digest='x',**extra)
    if vector is not None:row['vector']=vector
    workflow.write(db,S,key,'source_embedding',row)


def fill(rng,db,n,dims):
    base=[[rng.gauss(0,1) for _ in range(dims)] for _ in range(max(2,n//4))]
    for i in range(n):
        db.add_source(f's{i}',S,'u','user',''.join(rng.choices(WORDS,k=rng.randint(1,3))),f'2025-01-{1+i%28:02d}')
    with db._transaction(S):
        for i in range(n):
            v=list(rng.choice(base));roll=rng.random()
            if roll<.35:v=[x+rng.gauss(0,1e-8) for x in v]      # near ties, below float32
            elif roll<.5:v=[-x for x in v]
            elif roll<.6:v=[x*rng.choice((1e-9,1e9)) for x in v]
            elif roll<.65:v=v[:-1] or [1]
            elif roll<.7:v=None
            elif roll<.73:v=[0]*dims
            elif roll<.76:v=[True]*dims
            elif roll<.8:v=[rng.randint(-3,3) for _ in range(dims)]
            put(db,f'k{i}',f's{i}',v,model=M if rng.random()<.9 else 'other')
        for i in range(n//6):put(db,f'dup{i}',f's{rng.randrange(n)}',rng.choice(base))
        put(db,'gone','no-such-source',base[0])
    return base


class VectorInputs(unittest.TestCase):
    def setUp(self):
        self.db=self.new()

    def new(self,path=':memory:'):
        db=MemoryStore(path);self.addCleanup(db.close)
        if not db._db.execute('SELECT 1 FROM scopes').fetchone():
            db.create_scope(S,'u');db.add_entity('u',S,'小禾')
        return db

    def ask(self,db,vector,query='年糕',**kw):
        return local_lookup.source_ids(db,S,query,vector=vector,model_id=M,**kw)

    def slow(self,db,vector,query='年糕',**kw):
        with vector_inputs.disabled():return self.ask(db,vector,query,**kw)

    def test_same_ids_as_complete_scan(self):
        for seed in range(40):
            rng=random.Random(seed);db=self.new();dims=rng.choice((2,3,8,33));n=rng.randint(4,60)
            base=fill(rng,db,n,dims)
            for _ in range(4):
                q=rng.choice((rng.choice(base),[rng.gauss(0,1) for _ in range(dims)],[1]*dims))
                size=rng.choice((1,3,7,20,192));skip={f's{rng.randrange(n)}'}
                with patch.object(local_lookup,'SOURCE_LIMIT',size),patch.object(local_lookup,'RECENT_SOURCES',2),self.subTest(seed=seed,size=size):
                    self.assertEqual(self.ask(db,q,exclude=skip),self.slow(db,q,exclude=skip))
                    order={f's{i}':r for r,i in enumerate(rng.sample(range(n),n))}
                    unit=retrieval._vector(q)
                    got=vector_inputs.nearest(db,S,unit,M,order,size)
                    with vector_inputs.disabled():full=local_lookup._source_semantic(db,S,q,M,order)
                    self.assertIsNotNone(got)
                    self.assertEqual(got[:size],full[:size])

    def test_a_repeated_source_fills_one_slot(self):
        db=self.db;n=6
        for i in range(n):db.add_source(f's{i}',S,'u','user','风筝','2025-01-01')
        with db._transaction(S):
            for i in range(n):put(db,f'k{i}',f's{i}',[1,i/10])
            for j in range(4):put(db,f'again{j}','s0',[1,j/1000])
        with patch.object(local_lookup,'SOURCE_LIMIT',4),patch.object(local_lookup,'RECENT_SOURCES',0):
            self.assertEqual(self.ask(db,[1,0],'好吃')[0],['s0','s1','s2','s3'])
            self.assertEqual(self.slow(db,[1,0],'好吃')[0],['s0','s1','s2','s3'])

    def test_ordinary_question_does_not_decode_every_vector(self):
        rng=random.Random(5);fill(rng,self.db,50,8)
        order={f's{i}':i for i in range(50)}
        with patch.object(self.db,'_db',wraps=self.db._db) as spy:
            vector_inputs.nearest(self.db,S,retrieval._vector([1]*8),M,order,3)
            seen=[c for c in spy.execute.call_args_list if 'SELECT data FROM workflow_records' in c.args[0]]
            self.assertTrue(0<len(seen)<25,len(seen))
            spy.execute.reset_mock();self.ask(self.db,[1]*8)
            whole=[c for c in spy.execute.call_args_list if c.args[1:]==((S,'source_embedding'),)]
            self.assertEqual(whole,[])
            self.slow(self.db,[1]*8)
            self.assertTrue([c for c in spy.execute.call_args_list if c.args[1:]==((S,'source_embedding'),)])

    def test_every_write_is_followed(self):
        db=self.db
        for i in range(3):db.add_source(f's{i}',S,'u','user','风筝','2025-01-0'+str(i+1))
        def check(expected):
            order={'s0':0,'s1':1,'s2':2}
            self.assertEqual(vector_inputs.nearest(db,S,(1.0,0.0),M,order,9),expected)
            with vector_inputs.disabled():self.assertEqual(local_lookup._source_semantic(db,S,[1,0],M,order),expected)
        with db._transaction(S):
            for i in range(3):put(db,f'k{i}',f's{i}',[1,i])
        check(['s0','s1','s2'])
        with db._transaction(S):put(db,'k0','s0',[-1,0])
        check(['s1','s2'])
        with db._transaction(S):put(db,'k1','s1',None,stale=True)
        check(['s2'])
        with db._transaction(S):workflow.write(db,S,'k2','something_else',dict(id='k2',kind='something_else',source_id='s2',model_id=M,vector=[1,0]))
        check([])
        with db._transaction(S):put(db,'k2','s2',[1,1])
        check(['s2'])
        with db._transaction(S):db._db.execute("UPDATE workflow_records SET id='moved' WHERE id='k2'")
        check(['s2'])
        with db._transaction(S):db._db.execute("DELETE FROM workflow_records WHERE id='moved'")
        check([])
        self.assertEqual(db._db.execute("SELECT count(*) FROM vector_input_units WHERE id IN ('k2','moved')").fetchone()[0],0)

    def test_rolled_back_and_uncommitted_writes(self):
        db=self.db;db.add_source('s0',S,'u','user','风筝','2025-01-01');order={'s0':0}
        with self.assertRaises(RuntimeError),db._transaction(S):
            put(db,'k0','s0',[1,0])
            self.assertIsNone(vector_inputs.nearest(db,S,(1.0,0.0),M,order,9))
            self.assertEqual(local_lookup._source_semantic(db,S,[1,0],M,order),['s0'])
            raise RuntimeError
        self.assertEqual(vector_inputs.nearest(db,S,(1.0,0.0),M,order,9),[])

    def test_another_connection_and_an_older_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path=os.path.join(folder,'m.sqlite');a=self.new(path);b=self.new(path);order={'s0':0,'s1':1}
            for i in range(2):a.add_source(f's{i}',S,'u','user','风筝','2025-01-01')
            with a._transaction(S):put(a,'k0','s0',[1,0])
            self.assertEqual(vector_inputs.nearest(b,S,(1.0,0.0),M,order,9),['s0'])
            # A writer that never heard of this table still marks the row.
            b._vector_inputs_ready=False
            with b._transaction(S):put(b,'k1','s1',[1,1])
            self.assertIsNone(vector_inputs.nearest(a,S,(1.0,0.0),M,order,9))
            self.assertEqual(local_lookup._source_semantic(a,S,[1,0],M,order),['s0','s1'])
            a.add_source('later',S,'u','user','下雨','2025-01-02')
            self.assertEqual(vector_inputs.nearest(a,S,(1.0,0.0),M,order,9),['s0','s1'])
            for name in ('insert','update','delete'):a._db.execute('DROP TRIGGER vector_input_'+name)
            for name in ('meta','dirty','units'):a._db.execute('DROP TABLE vector_input_'+name)
            a.close();b.close();c=self.new(path)
            self.assertEqual(vector_inputs.nearest(c,S,(1.0,0.0),M,order,9),['s0','s1'])

    def test_unusual_rows_and_functions_use_the_complete_reader(self):
        db=self.db;db.add_source('s0',S,'u','user','风筝','2025-01-01');order={'s0':0}
        with db._transaction(S):put(db,'k0','s0',[1,0])
        ask=lambda:vector_inputs.nearest(db,S,(1.0,0.0),M,order,9)
        self.assertEqual(ask(),['s0'])
        with patch.object(local_lookup,'_cosine',lambda a,b:.5):self.assertIsNone(ask())
        with patch.object(json,'loads',lambda *a,**k:{}):self.assertIsNone(ask())
        self.assertIsNone(vector_inputs.nearest(db,S,(1.0,0.0),7,order,9))
        with self.assertRaises(ScopeError):vector_inputs.nearest(db,'nowhere',(1.0,0.0),M,order,9)
        for bad in ('{"source_id":["s0"],"model_id":"synthetic","vector":[1,0]}','[]','{"source_id":"s0","model_id":"synthetic","vector":[1'+'0'*400+',0]}'):
            with self.subTest(bad=bad[:40]):
                with db._transaction(S):
                    db._db.execute("INSERT OR REPLACE INTO workflow_records VALUES(?,?,?,?)",(S,'odd','source_embedding',bad))
                self.assertIsNone(ask())
                with self.assertRaises((TypeError,AttributeError,OverflowError)):local_lookup._source_semantic(db,S,[1,0],M,order)
        with db._transaction(S):db._db.execute("DELETE FROM workflow_records WHERE id='odd'")
        self.assertEqual(ask(),['s0'])

    def test_unit_vector_keeps_its_checks(self):
        class Kind(float):pass
        unit=retrieval._vector
        self.assertEqual(unit([3,4]),(.6,.8));self.assertEqual(unit((Kind(3),4.0)),(.6,.8))
        for bad,text in ((None,'nonempty'),([],'nonempty'),('12','nonempty'),([True,1],'finite numbers'),(['1',2],'finite numbers'),
                         ([float('nan'),1],'finite numbers'),([float('inf'),1],'finite numbers'),([0,0.0],'nonzero norm'),([1.7e308]*2,'nonzero norm')):
            with self.subTest(bad=bad),self.assertRaisesRegex(ValueError,text):unit(bad)
        with self.assertRaises(OverflowError):unit([10**400])

    def test_real_index_worker_keeps_the_copy_current(self):
        class Model:
            model_id=M;dimensions=2
            def embed(self,texts):return [[1,len(t)%5] for t in texts]
        db=self.db
        for i in range(5):db.add_source(f's{i}',S,'u','user','风筝'*(i+1),'2025-01-01')
        self.assertEqual(semantic_index.run_once(db,S,Model,include_sources=True)['indexed'],5)
        count=lambda:db._db.execute('SELECT count(unit) FROM vector_input_units').fetchone()[0]
        self.assertEqual(count(),5)
        db.delete_source(S,'s1',db.revision(S))
        semantic_index.run_once(db,S,Model,include_sources=True)
        self.assertEqual(self.ask(db,[1,0]),self.slow(db,[1,0]))
        self.assertEqual(count(),4)

    def test_numeric_subclass_does_not_need_hashable_type(self):
        class NumberType(type):
            __hash__ = None

        class Measurement(float, metaclass=NumberType):
            pass

        self.assertEqual(retrieval._vector([Measurement(3), 4.0]), (0.6, 0.8))

    def test_partial_projection_loss_is_repaired_on_reopen(self):
        for missing in ('TABLE vector_input_units','TABLE vector_input_dirty','TRIGGER vector_input_insert'):
            with self.subTest(missing=missing),tempfile.TemporaryDirectory() as folder:
                path=os.path.join(folder,'synthetic.sqlite')
                db=self.new(path)
                with db._transaction(S):put(db,'k0','s0',[1,0])
                db._db.execute('DROP '+missing)
                if missing.startswith('TRIGGER'):
                    with db._transaction(S):put(db,'k1','s1',[1,1])
                db.close()
                with MemoryStore(path) as rebuilt:
                    order={'s0':0,'s1':1}
                    expected=local_lookup._source_semantic(rebuilt,S,[1,0],M,order)
                    self.assertIn('s0',expected)
                    self.assertEqual(vector_inputs.nearest(rebuilt,S,(1.,0.),M,order,2),expected)

    def test_retirement_between_scoring_and_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            path=os.path.join(folder,'synthetic.sqlite')
            first=self.new(path);other=self.new(path)
            with first._transaction(S):
                put(first,'k0','s0',[1,0]);put(first,'k1','s1',[1,1])
            real=first._db
            changed=[]
            def execute(sql,*args,**kwargs):
                if not changed and sql.startswith('SELECT data FROM workflow_records WHERE scope_id=? AND id=?'):
                    changed.append(True)
                    with other._transaction(S):
                        other._db.execute("DELETE FROM workflow_records WHERE scope_id=? AND id='k0'",(S,))
                return real.execute(sql,*args,**kwargs)
            with patch.object(first,'_db',wraps=real) as spy:
                spy.execute.side_effect=execute
                got=local_lookup._source_semantic(first,S,[1,0],M,{'s0':0,'s1':1},limit=1)
            self.assertTrue(changed)
            self.assertEqual(got,['s1'])
            first.close();other.close()

    def test_full_reader_and_real_three_lane_budget(self):
        db=self.db
        order={f's{i}':i for i in range(360)}
        with db._transaction(S):
            for i,sid in enumerate(order):
                put(db,'row'+sid,sid,[1,i/250])
            for i in range(25):put(db,f'repeat{i}','s0',[1,0])
        args=(db,S,[1,0],M,order)
        all_rows=local_lookup._source_semantic(*args)
        self.assertEqual(len(all_rows),385)
        cap=local_lookup.SOURCE_LIMIT
        self.assertEqual(cap,192)
        prefix=local_lookup._source_semantic(*args,limit=cap)
        self.assertLess(len(prefix),len(all_rows))
        latest=[f's{i}' for i in range(48)]
        for recent,lexical in (([],[]),(latest,latest),(latest,list(order)[::4])):
            self.assertEqual(local_lookup._interleave([recent,lexical,prefix],cap),
                             local_lookup._interleave([recent,lexical,all_rows],cap))


if __name__=='__main__':unittest.main()
