"""Proactive admission after ranking; no extra classifier or provider call."""
import math

# Frozen after the complete fictional dev batch, never from holdout feedback.
# The high=.65 threshold is fixed for this configuration. Validate it on
# held-out examples before using it in a different application.
DEFAULT_RULE = {'kind': 'gaphigh', 'minimum': 0.60, 'gap': 0.20, 'high': 0.65}
CALIBRATION = {'model': 'voyage/rerank-2.5:companion-material-v1',
               'date': '2026-11-25', 'status': 'frozen', 'rule_version': 'v102-dev'}


def admit(ranked, rule=None):
    rule=dict(DEFAULT_RULE if rule is None else rule)
    kind=rule.get('kind')
    expected={'kind','minimum'} | ({'gap'} if kind in {'gap','gaphigh'} else set()) | ({'high'} if kind=='gaphigh' else set())
    if kind not in {'absolute','gap','gaphigh'} or set(rule)!=expected:
        raise ValueError('Unknown rerank admission rule')
    if any(type(rule[k]) not in (int,float) or not math.isfinite(rule[k]) or not 0<=rule[k]<=1
           for k in expected-{'kind'}):raise ValueError('Invalid admission parameter')
    if kind=='gaphigh' and rule['high']<=rule['minimum']:raise ValueError('High score must exceed the unchanged minimum')
    rows=sorted(ranked,key=lambda r:(-r['rerank_score'],r['id']))
    separated=True
    if kind in {'gap','gaphigh'} and rows:
        separated=rows[0]['rerank_score']-rows[min(4,len(rows)-1)]['rerank_score']>=rule['gap']
    high=bool(kind=='gaphigh' and rows and rows[0]['rerank_score']>=rule['high'])
    selected=[r for r in rows if (separated or high) and r['rerank_score']>0 and r['rerank_score']>=rule['minimum']]
    return selected,dict(rule=rule,scored=len(rows),admitted=len(selected),gap_passed=separated,high_score_passed=high)
