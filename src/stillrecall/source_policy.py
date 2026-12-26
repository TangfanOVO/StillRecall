"""Trusted host channel defaults. No text classifiers or implicit promotion."""
from .store import ValidationError

DEFAULT=dict(storage='persist',allow_recall=True,index_allowed=True,recap_allowed=True)


def rules(channels=None):
    if channels is None:return {'default':dict(DEFAULT)}
    if not isinstance(channels,dict) or not channels:raise ValidationError('Channel rules required')
    result={}
    for name,options in channels.items():
        if not isinstance(name,str) or not name or len(name)>64 or not isinstance(options,dict) or set(options)-set(DEFAULT):
            raise ValidationError('Invalid channel policy')
        value={**DEFAULT,**options}
        if value['storage'] not in {'persist','ephemeral'} or any(type(value[k]) is not bool for k in DEFAULT if k!='storage'):
            raise ValidationError('Explicit channel policy types required')
        result[name]=value
    return result


def context(value):
    if value is None:return {}
    if (not isinstance(value,dict) or set(value)!={'channel','scene','index_allowed','recap_allowed'} or
        any(not isinstance(value[k],str) or not value[k] or len(value[k])>64 for k in ('channel','scene')) or
        any(type(value[k]) is not bool for k in ('index_allowed','recap_allowed'))):raise ValidationError('Invalid source context')
    return dict(value)
