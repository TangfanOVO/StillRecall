"""Literal ranges in the original, not semantic equivalence or rewritten text.

Sentence boundaries are shared by source segmentation and reply-end checks.
Weak layout/symbol boundaries also use visible comma/space reply endpoints,
under the user's conservative disclosure/erasure policy. These ranges are not
semantic identity evidence. Identifiers/numbers and combining marks survive.
"""
import unicodedata

QUOTES = {'「':'」', '『':'』', '“':'”', '‘':'’', '"':'"', "'":"'"}
QUOTE_CHARS = frozenset(QUOTES) | frozenset(QUOTES.values())
HARD = frozenset('。！？!?；;\n\r')
CHAT = frozenset('～~…⋯')
PAIRS = {'(':')', '（':'）', '[':']', '【':'】', '{':'}', '〔':'〕'}


def _han(char):
    return unicodedata.name(char, '').startswith(('CJK UNIFIED IDEOGRAPH', 'CJK COMPATIBILITY IDEOGRAPH'))


def _word(char):
    return bool(char) and unicodedata.category(char)[0] in 'LNM'


def _paired_end(text,index):
    if text[index] not in PAIRS:return None
    stack=[]
    for i in range(index,len(text)):
        char=text[i]
        if char in PAIRS:stack.append(PAIRS[char])
        elif char in PAIRS.values():
            if not stack or char!=stack.pop():return None
            if not stack:return i+1
    return None


def _structure(text,index):
    # An initial parenthetical is a separate visible unit, not erased text.
    if not text[:index].strip():
        end=_paired_end(text,index)
        if end and end<len(text) and _han(text[end]):return end,True
    if not index or not _han(text[index-1]) or _han(text[index]):return None
    end=index
    while end<len(text) and not _han(text[end]) and text[end] not in HARD:end+=1
    run=text[index:end]
    if not run:return None
    # Never classify mixed identifiers/numbers as decoration. Parenthesized
    # emoticons may contain letters, but require an internal decoration mark.
    symbolic=any(unicodedata.category(c)[0]=='S' for c in run) and all(_noise(c) for c in run)
    decorated=False
    for offset,c in enumerate(run):
        if c not in PAIRS:continue
        stop=_paired_end(run,offset)
        if stop and not any(c.isnumeric() for c in run) and any(ord(x)>127 and unicodedata.category(x)[0] in 'PS' and x not in PAIRS and x not in PAIRS.values()
                        for x in run[offset+1:stop-1]):
            decorated=True;break
    return (end,True) if symbolic or decorated else None


def _boundary(text, index):
    """Return (end, weak) for one delimiter, otherwise None."""
    char = text[index]
    if char in HARD:return index+1, False
    if char in CHAT or text.startswith('...', index):
        end=index+1
        while end<len(text) and (text[end] in CHAT or text[end]=='.' and char=='.'):end+=1
        left=text[index-1] if index else '';right=text[end:end+1]
        # Numeric ranges and identifiers such as 5~8 or a~b are not sentences.
        if (_word(left) and _word(right) and not _han(left) and not _han(right)
                or not left and char in '~～' and right in ('/','\\')):
            return end, None  # Skip the whole lexical run without splitting it.
        return end, False
    if char=='.' and index and (index+1==len(text) or text[index+1].isspace() or text[index+1] in QUOTE_CHARS):
        return index+1, False
    if char.isspace():
        end=index+1
        while end<len(text) and text[end].isspace() and text[end] not in HARD:end+=1
        if index and end<len(text) and _han(text[index-1]) and _han(text[end]):return end, True
    return _structure(text,index)


def _noise(char):
    # Variation selectors / joiners travel with an outer symbol run, while
    # ordinary combining marks (e.g. an accented letter) remain lexical text.
    return char.isspace() or unicodedata.category(char)[0] in 'PS' or char in '\ufe0e\ufe0f\u200d'


def _quote_ranges(text):
    """Balanced complete ranges; an invalid outer pair grants no children."""
    stack=[];pending=[]
    for i,char in enumerate(text):
        # Apostrophes inside a Latin word/name (or its possessive tail) are
        # lexical, including when the word sits inside an outer quotation.
        previous=text[i-1] if i else '';following=text[i+1:i+2]
        if char in ("'",'’') and _word(previous) and not _han(previous):
            if (_word(following) and not _han(following)
                    or not stack or stack[-1][1]!=char):continue
        if stack and char==stack[-1][1]:
            start,_=stack.pop();pending.append((start,i+1))
            if not stack:yield from pending;pending=[]
        elif char in QUOTES:stack.append((i,QUOTES[char]))
        elif char in QUOTE_CHARS:stack=[];pending=[]


def _trim(text, start, end):
    while start<end and text[start].isspace():start+=1
    while start<end and (text[end-1].isspace()
                        or text[end-1] in HARD or text[end-1] in CHAT or text[end-1]=='.'):end-=1
    # Remove a complete outer wrapper, never the closer of an inner quote.
    while start<end and text[start] in QUOTES and (0,end-start) in set(_quote_ranges(text[start:end])):
        start+=1;end-=1
        while start<end and text[start].isspace():start+=1
        while start<end and (text[end-1].isspace() or text[end-1] in HARD or text[end-1] in CHAT or text[end-1]=='.'):end-=1
    left=start
    while left<end and text[left] not in QUOTE_CHARS and _noise(text[left]):left+=1
    if left>start and left<end and (_han(text[left]) or any(c.isspace() for c in text[start:left])):
        start=left
    right=end
    while right>start and text[right-1] not in QUOTE_CHARS and _noise(text[right-1]):right-=1
    if right<end:
        run=text[right:end]
        # A Chinese/space-separated decorative tail can be discarded. A
        # lexical suffix in C++, C#, 5%, path/ or name[] must not be discarded.
        if (right>start and _han(text[right-1]) or any(c.isspace() for c in run)
                or all(c in HARD or c in QUOTE_CHARS or c=='.' for c in run)):
            end=right
    return start,end


def _units(text):
    """Yield (start, end, touches weak boundary, end itself is weak).

    A layout space before the words cannot weaken a full stop after them.
    """
    a,b=_trim(text,0,len(text))
    if a<b:yield a,b,False,False
    start=index=0;left_weak=False
    while index<len(text):
        edge=_boundary(text,index)
        if edge is None:index+=1;continue
        end,weak=edge;a,b=_trim(text,start,index)
        if weak is None:index=end;continue
        if a<b:yield a,b,left_weak or weak,weak
        start=index=end;left_weak=weak
    a,b=_trim(text,start,len(text))
    if a<b:yield a,b,left_weak,False


def _tail_prefix(text, start, end):
    """User-approved ambiguous tail suppression, never an identity split."""
    cut=end
    while cut>start and text[cut-1].isascii() and text[cut-1].isalnum():cut-=1
    if cut==end:return None
    while cut>start and text[cut-1].isspace():cut-=1
    return (start,cut) if start<cut<end and _han(text[cut-1]) else None


def _source_units(text):
    yield from _units(text)
    # Quotes adjoining a subject/name are not independent source units.
    # Delay nested ranges until their outer pair closes: a missing/crossed
    # pair must not grant a falsely truncated fragment.
    for start,stop in _quote_ranges(text):
        if start==0 or text[start-1].isspace() or text[start-1] in HARD or text[start-1] in ':：':
            begin,end=start+1,stop-1
            for a,b,weak,end_weak in _units(text[begin:end]):
                yield begin+a,begin+b,weak,end_weak


def literal_copy_spans(text, body, known=()):
    if not text or not body:return []
    whole=_trim(body,0,len(body));quoted=[]
    for start,stop in _quote_ranges(body):quoted.append(_trim(body,start+1,stop-1))
    # Conservatively suppress ambiguous copies,
    # including erasure. Still require an existing source unit and a visible
    # reply endpoint. The terminal Han/ASCII prefix below
    # is a conservative control only, never identity equivalence.
    ends={b for _,b,_,end_weak in _units(body) if not end_weak}|{b for _,b in quoted}
    ends.update(i for i,c in enumerate(body) if c in '，,、' or c.isspace())
    found=set()
    def matches(part, weak=False, explicit=False):
        if not part:return False
        if not explicit and len(''.join(part.split()))<4:
            return body[whole[0]:whole[1]]==part or any(body[a:b]==part for a,b in quoted)
        index=body.find(part)
        while index>=0:
            if not weak or index+len(part) in ends:return True
            index=body.find(part,index+1)
        return False
    for a,b,weak,_ in _source_units(text):
        if matches(text[a:b],weak):found.add((a,b,text[a:b]))
        prefix=_tail_prefix(text,a,b)
        if prefix is not None:
            x,y=prefix
            if matches(text[x:y],weak=True):found.add((x,y,text[x:y]))
    for excerpt in known:
        a,b=_trim(excerpt,0,len(excerpt));part=excerpt[a:b]
        if not matches(part,explicit=True):continue
        start=text.find(part)
        while start>=0:
            found.add((start,start+len(part),part));start=text.find(part,start+1)
    return [dict(start=a,end=b,quote=q) for a,b,q in sorted(found)]


def literal_copy(text, body, known=()):
    return bool(literal_copy_spans(text,body,known))
