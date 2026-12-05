"""Per-store retrieval tuning: `config set retrieval_tuning '{"KEY": value, ...}'` overrides a few retrieval constants.

Only the keys in TUNABLE, each within its range, are accepted (settings.validate). A key the store does not set keeps the
code default, read at call time, so the code constants stay the defaults and tests can still patch them. MODEL_ONLY keys
act only with a semantic model installed; without one they are stored but change nothing. evaluation/tune_retrieval.py
proposes values from labeled prompts and prints the command; it never writes the store.
"""
from __future__ import annotations
import json
from pathlib import Path

# key: (low, high), both inclusive.
TUNABLE={
    'STRONG_COVERAGE':(0.5,0.95),        # body coverage that makes a kept hit strong (search.strong)
    'STRONG_MARGIN':(0.0,0.25),          # similarity above the threshold that keeps a meaning-only hit and makes it strong
    'COVERAGE_FLOOR_MARGIN':(0.0,0.2),   # how far under the threshold a body-coverage hit's meaning may be
    'min_similarity':(0.3,0.7),          # the model's similarity threshold (semantic.threshold)
    'STRENGTH_NUDGE':(0.0,0.1),          # most a note's recent use raises its score (usage)
    'LEXICAL_BODY_COVERAGE':(0.5,1.0),   # with no model: the share of the prompt's words a note's body must hold
    'LEXICAL_IDF_COVERAGE':(0.0,1.0),    # with no model: that share weighted by word rarity (search.idf_coverage); 0 turns it off
    'LEXICAL_TITLE_RANK':(0.0,4.0),      # with no model: rank boost for the share of the prompt's words in a kept note's title; 0 turns it off
    'LEXICAL_BLOCK_WORDS':(0,20000),     # with no model: notes longer than this many words are judged on their best block (search.block_coverage); 0 turns it off
}
MODEL_ONLY=('STRONG_MARGIN','COVERAGE_FLOOR_MARGIN','min_similarity')
_cache={}   # str(bindings path) -> (mtime_ns, size, overrides)

def validate(value):
    """The overrides as stored; ValueError (invalid_value) for an unknown key or a value outside its range."""
    if not isinstance(value,dict):raise ValueError('invalid_value: retrieval_tuning maps tunable names to numbers, for example {"STRONG_COVERAGE": 0.8}')
    out={}
    for key,number in value.items():
        if key not in TUNABLE:raise ValueError(f"invalid_value: retrieval_tuning has no key {key!r}; tunable: {', '.join(TUNABLE)}")
        low,high=TUNABLE[key]
        if isinstance(number,bool) or not isinstance(number,(int,float)) or not low<=number<=high:
            raise ValueError(f'invalid_value: retrieval_tuning.{key} is a number from {low} to {high}')
        out[key]=float(number)
    return out

def overrides(root):
    """The store's valid overrides ({} when none). Cached per bindings.json version; an invalid stored value is ignored."""
    path=Path(root)/'bindings.json'
    try:stat=path.stat()
    except OSError:return {}
    key=str(path);hit=_cache.get(key)
    if hit and hit[0]==stat.st_mtime_ns and hit[1]==stat.st_size:return hit[2]
    try:found=json.loads(path.read_text(encoding='utf-8-sig')).get('retrieval_tuning') or {}
    except (OSError,ValueError,AttributeError):found={}
    try:found=validate(found)
    except ValueError:found={}
    if len(_cache)>32:_cache.clear()
    _cache[key]=(stat.st_mtime_ns,stat.st_size,found)
    return found

def value(root,name,default):
    """The store's override for name, else default (the code constant, passed by the caller)."""
    if root is None:return default
    return overrides(root).get(name,default)
