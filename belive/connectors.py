"""Bounded official reads and an approved notification gateway. Never automate login."""
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode,urlsplit,parse_qsl,unquote
from urllib.request import Request,build_opener,HTTPRedirectHandler
from belive.store import bounded,now,digest,redact
from belive.credentials import get_value,credential_scope

THREADS_API = 'https://graph.threads.com/v1.0/'
THREADS_POST_LIMIT = 25
THREADS_REPLY_LIMIT = 25
THREADS_IMPORT_LIMIT = 25
FACEBOOK_POST_LIMIT = 25
FACEBOOK_COMMENT_LIMIT = 25
FACEBOOK_IMPORT_LIMIT = 25
FOLLOWUP_CASE_LIMIT = 10
FOLLOWUP_ITEM_LIMIT = 25
FOLLOWUP_RECEIPT_LIMIT = 3
DEFAULT_LOOKBACK_DAYS = 30
FACEBOOK_LOOKBACK_DAYS = DEFAULT_LOOKBACK_DAYS

class FollowupReadFailure(ValueError):
    """Retain successful bounded reads without presenting a partial check as complete."""
    def __init__(self,rows,failed_count):
        super().__init__('FOLLOWUP_READ_FAILED')
        self.rows=rows[:FOLLOWUP_ITEM_LIMIT]
        self.failed_count=failed_count

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def request_json(url,token='',payload=None,headers=None,method=None):
    request_headers={'Accept':'application/json',**(headers or {})}
    if token:request_headers['Authorization']='Bearer '+token
    body=None if payload is None else json.dumps(payload).encode()
    if body is not None:request_headers['Content-Type']='application/json'
    with build_opener(NoRedirect).open(Request(url,data=body,headers=request_headers,method=method),timeout=20) as response:
        data=response.read(1_000_001)
        if len(data)>1_000_000:raise ValueError('RESPONSE_TOO_LARGE')
        return json.loads(data) if data else {}

def validate_source(p):
    platform=p.get('platform');resource=p.get('resource','')
    if p.get('authorised') is not True:raise ValueError('Confirm this exact public API resource is authorised for your use')
    if platform=='GOOGLE':
        valid=bool(re.fullmatch(r'accounts/[0-9]+/locations/[0-9]+',resource))
    elif platform=='FACEBOOK':valid=bool(re.fullmatch(r'(?:\d+/feed|\d+(?:_\d+)*/comments)',resource))
    elif platform=='THREADS':valid=bool(re.fullmatch(r'[0-9]+/(?:replies|threads)',resource))
    else:valid=False
    if not valid:raise ValueError('Use a selected Google location, Facebook Page feed/post comments, or Threads post replies resource')
    source={'id':p.get('id') or 'SRC-'+secrets.token_hex(5),'platform':platform,'resource':resource,
            'enabled':p.get('enabled',True) is True,'authorised':True,'last_scan':None,'next_scan':now(),'status':'READY','error':''}
    days=p.get('lookback_days',DEFAULT_LOOKBACK_DAYS)
    if type(days) is not int or not 1<=days<=365:raise ValueError('Lookback must be a whole number from 1 to 365 days')
    source['lookback_days']=days
    if 'own_reply_test_id' in p or 'own_reply_test_expires_at' in p:
        if platform!='THREADS':raise ValueError('Own-account test replies are supported only for Threads')
        test_id=p.get('own_reply_test_id');expires=p.get('own_reply_test_expires_at')
        if test_id in (None,'') and expires in (None,''):
            source.update(own_reply_test_id='',own_reply_test_expires_at='')
        else:
            expiry=_source_datetime(expires);current=datetime.now(timezone.utc)
            if (not isinstance(test_id,str) or not re.fullmatch(r'\d+',test_id)
                    or expiry is None or not current<expiry<=current+timedelta(hours=1)):
                raise ValueError('Select one numeric Threads test reply ID and a future expiry within one hour')
            source.update(own_reply_test_id=test_id,own_reply_test_expires_at=expiry.isoformat())
    if 'public_test' in p:
        if platform!='FACEBOOK':raise ValueError('Registered public test comments are supported only for Facebook')
        registration=p['public_test']
        if registration is None:source['public_test']=None
        else:
            fields={'comment_id','parent_id','author_key','text_sha256','expires_at'}
            if not isinstance(registration,dict) or set(registration)!=fields:
                raise ValueError('Register one exact Facebook test comment, parent, author, text hash and expiry')
            expiry=_source_datetime(registration.get('expires_at'));current=datetime.now(timezone.utc)
            if (not isinstance(registration['comment_id'],str) or not re.fullmatch(r'\d+(?:_\d+)*',registration['comment_id'])
                    or not isinstance(registration['parent_id'],str) or not re.fullmatch(r'\d+_\d+',registration['parent_id'])
                    or not isinstance(registration['author_key'],str) or not re.fullmatch(r'FACEBOOK:\d+',registration['author_key'])
                    or not isinstance(registration['text_sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',registration['text_sha256'])
                    or expiry is None or not current<expiry<=current+timedelta(hours=1)):
                raise ValueError('Use exact provider IDs, a SHA256 text hash and an expiry within one hour')
            parent=registration['parent_id'];page=parent.split('_')[0]
            if ((resource.endswith('/feed') and resource.split('/')[0]!=page)
                    or (resource.endswith('/comments') and resource.rsplit('/',1)[0]!=parent)
                    or registration['author_key']=='FACEBOOK:'+page):
                raise ValueError('The test comment must belong to this selected Page/post and a separate personal author')
            source['public_test']={**registration,'expires_at':expiry.isoformat()}
    if platform=='THREADS' and resource.endswith('/threads') and p.get('account_name'):
        if not isinstance(p['account_name'],str) or not re.fullmatch(r'[A-Za-z0-9_.]{1,60}',p['account_name']):
            raise ValueError('Invalid Threads account name')
        source['account_name']=p['account_name']
    return source


def resolve_threads_account(payload):
    """Bind the friendly setup option to the authenticated account, before saving it."""
    if payload.get('authorised') is not True:
        raise ValueError('Confirm this connected Threads account is authorised for collection')
    token=get_value('BELIVE_THREADS_TOKEN','')
    if not token:
        raise ValueError('Save your Threads access token in Connection settings first')
    try:
        profile=request_json(THREADS_API+'me?'+urlencode({'fields':'id,username'}),token)
        account_id=profile.get('id');username=profile.get('username')
        if not isinstance(account_id,str) or not re.fullmatch(r'[0-9]+',account_id):
            raise ValueError()
        if not isinstance(username,str) or not re.fullmatch(r'[A-Za-z0-9_.]{1,60}',username):
            raise ValueError()
    except Exception:
        raise ValueError('Threads account could not be read. Check the saved token and its permissions.') from None
    return {**payload,'resource':account_id+'/threads','account_name':username}


def _threads_item(item,parent_id=None):
    source_id=item.get('id')
    if not isinstance(source_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,250}',source_id):
        raise ValueError('Invalid Threads reply identifier')
    result={'id':source_id,'text':item.get('text','')}
    if parent_id:result['parent_source_id']=parent_id
    author=_public_author_key('THREADS',item)
    root=_edge_id(item.get('root_post'))
    immediate=_edge_id(item.get('replied_to'))
    if (author and parent_id and (not root or root==parent_id)
            and (not immediate or immediate==parent_id)):
        result.update(source_author_key=author,platform_root_id=parent_id,provider_verified=True)
    if isinstance(item.get('timestamp'),str):result['source_created_at']=item['timestamp'][:80]
    link=item.get('permalink','')
    if isinstance(link,str) and len(link)<=2000:
        parsed=urlsplit(link)
        if (parsed.scheme=='https' and parsed.netloc.lower() in {'threads.com','www.threads.com','threads.net','www.threads.net'}
                and re.fullmatch(r'/(?:@[^/]+/post|t)/[A-Za-z0-9_-]+/?',parsed.path)):
            result['public_url']=parsed._replace(query='',fragment='').geturl()
    return result


def _threads_data(response):
    if not isinstance(response,dict) or response.get('error') or not isinstance(response.get('data'),list):
        raise ValueError('Invalid Threads API collection response')
    return response['data']

def facebook_permalink_url(value, *, comment=False):
    """Keep safe API-returned object links, never a guessed URL built from an ID."""
    if (not isinstance(value,str) or not value or len(value)>2000
            or re.search(r'[\x00-\x20\x7f\\]',value)
            or re.search(r'[\x00-\x20\x7f\\]',unquote(value))):return None
    try:
        url=urlsplit(value)
        if url.scheme!='https' or url.netloc.lower() not in {'facebook.com','www.facebook.com','m.facebook.com'}:return None
        kept=[];seen=set()
        for key,number in parse_qsl(url.query,keep_blank_values=True):
            if key not in {'id','story_fbid','fbid','v','comment_id','reply_comment_id'}:continue
            if key in seen:return None
            valid=(re.fullmatch(r'(?:\d+|pfbid[A-Za-z0-9]+)',number) if key=='story_fbid'
                   else re.fullmatch(r'\d+(?:_\d+)*',number))
            if not valid:return None
            seen.add(key);kept.append((key,number))
        path=url.path
        post_path=bool(re.fullmatch(r'/[A-Za-z0-9_.-]+/(?:posts|videos)/[A-Za-z0-9_-]+/?',path)
                       or re.fullmatch(r'/(?:\d+(?:_\d+)*|pfbid[A-Za-z0-9]+)/?',path))
        php_path=path in {'/permalink.php','/story.php'} and {'id','story_fbid'}<=seen
        photo_path=path in {'/photo.php','/photo/','/photo'} and 'fbid' in seen
        watch_path=path in {'/watch','/watch/'} and 'v' in seen
        if not (post_path or php_path or photo_path or watch_path):return None
        if comment and not ({'comment_id','reply_comment_id'}&seen):return None
        return url._replace(netloc=url.netloc.lower(),query=urlencode(kept),fragment='').geturl()
    except ValueError:return None


def _facebook_data(response):
    if not isinstance(response,dict) or response.get('error') or not isinstance(response.get('data'),list):
        raise ValueError('Invalid Facebook API collection response')
    return response['data']


def _collection_window(source):
    days=source.get('lookback_days',DEFAULT_LOOKBACK_DAYS)
    if type(days) is not int or not 1<=days<=365:raise ValueError('Invalid source lookback')
    current=datetime.now(timezone.utc)
    return current-timedelta(days=days),current


def _source_datetime(value):
    if not isinstance(value,str) or len(value)>80:return None
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None
    except (ValueError,OverflowError):return None


def _recent(value,window):
    parsed=_source_datetime(value)
    return parsed is not None and window[0]<=parsed<=window[1]


def _threads_reply(item,source,window,parent_id=None):
    if not isinstance(item,dict) or not isinstance(item.get('text'),str) or not item['text'].strip() or not _recent(item.get('timestamp'),window):return None
    # Replies to a comment belong to the verified continuation reader, never a new complaint.
    if (item.get('is_private') is True or item.get('hide_status') in {'HIDDEN','COVERED','BLOCKED','RESTRICTED'}
            or any(item.get(key) is not None and _edge_id(item[key])!=parent_id for key in ('root_post','replied_to'))):
        return None
    own=item.get('is_reply_owned_by_me') is True
    if item.get('id')==source.get('own_reply_test_id') and not own:return None
    if own:
        expiry=_source_datetime(source.get('own_reply_test_expires_at'))
        # One exact, visibly labelled input is allowed for a short demonstration only.
        if (source.get('own_reply_test_used_at') or item.get('id')!=source.get('own_reply_test_id')
                or expiry is None or not window[1]<expiry<=window[1]+timedelta(hours=1)
                or not isinstance(item.get('text'),str) or not re.search(r'\bBELIVE TEST\b',item['text'],re.I)):
            return None
    row=_threads_item(item,parent_id)
    if own:row.update(public_source_kind='THREADS_OWN_REPLY_TEST',test_only=True,source_author_type='CONNECTED_ACCOUNT')
    return row


def _facebook_item(item,parent_id,parent_url,page_id):
    if not isinstance(item,dict) or item.get('is_private') is True:return None
    if item.get('parent') is not None and _edge_id(item['parent'])!=parent_id:return None
    source_id=item.get('id')
    if not isinstance(source_id,str) or not re.fullmatch(r'\d+(?:_\d+)*',source_id):
        raise ValueError('Invalid Facebook comment identifier')
    author=item.get('from') or {}
    if isinstance(author,dict) and author.get('id')==page_id:return None
    text=item.get('message','')
    if not isinstance(text,str) or not text.strip():return None
    result={'id':source_id,'text':text,'parent_source_id':parent_id,'public_source_kind':'FACEBOOK_COMMENT'}
    author_key=_public_author_key('FACEBOOK',item)
    immediate=_edge_id(item.get('parent'))
    if author_key and (not immediate or immediate==parent_id):
        result.update(source_author_key=author_key,platform_root_id=parent_id,provider_verified=True)
    link=facebook_permalink_url(item.get('permalink_url'),comment=True)
    if link:result['public_url']=link
    if parent_url:result['parent_public_url']=parent_url
    if isinstance(item.get('created_time'),str):result['source_created_at']=item['created_time'][:80]
    return result


def _facebook_comments(base,parent_id,parent_url,page_id,token,window):
    response=request_json(base+parent_id+'/comments?'+urlencode({
        'fields':'id,message,from,parent,created_time,permalink_url,is_private','limit':FACEBOOK_COMMENT_LIMIT,
        'filter':'toplevel','order':'reverse_chronological'}),token)
    rows=[]
    for item in _facebook_data(response)[:FACEBOOK_COMMENT_LIMIT]:
        if not isinstance(item,dict) or not _recent(item.get('created_time'),window):continue
        row=_facebook_item(item,parent_id,parent_url,page_id)
        if row:rows.append(row)
    return rows


def _facebook_source(source,token,version,window):
    resource=source['resource'];base='https://graph.facebook.com/'+version+'/'
    if resource.endswith('/feed'):
        page_id=resource.split('/')[0]
        cutoff,current=window
        response=request_json(base+page_id+'/posts?'+urlencode({
            'fields':'id,from,permalink_url,created_time','limit':FACEBOOK_POST_LIMIT,
            'since':int(cutoff.timestamp())}),token)
        rows=[]
        for post in _facebook_data(response)[:FACEBOOK_POST_LIMIT]:
            if not isinstance(post,dict):continue
            post_id=post.get('id','');author=post.get('from') or {}
            if not isinstance(post_id,str) or not re.fullmatch(r'\d+(?:_\d+)*',post_id):raise ValueError('Invalid Facebook post identifier')
            # /Page/posts is Page-owned; a supplied conflicting author is still rejected.
            if isinstance(author,dict) and author.get('id') not in {None,page_id}:continue
            if not _recent(post.get('created_time'),window):continue
            rows.extend(_facebook_comments(base,post_id,facebook_permalink_url(post.get('permalink_url')),page_id,token,window))
        return rows
    parent_id=resource.rsplit('/',1)[0]
    parent=request_json(base+parent_id+'?'+urlencode({'fields':'id,from,permalink_url'}),token)
    if not isinstance(parent,dict) or parent.get('error') or parent.get('id')!=parent_id:
        raise ValueError('Facebook returned a different parent post')
    author=parent.get('from') or {};page_id=author.get('id') if isinstance(author,dict) else None
    if not isinstance(page_id,str) or not re.fullmatch(r'\d+',page_id):raise ValueError('Facebook parent Page could not be identified')
    return _facebook_comments(base,parent_id,facebook_permalink_url(parent.get('permalink_url')),page_id,token,window)


def public_link_platform(value):
    from urllib.parse import urlsplit
    if not isinstance(value,str) or len(value)>2000 or re.search(r'\s',value):
        raise ValueError('Enter a public Google review, Facebook or Threads link')
    url=urlsplit(value)
    host=url.netloc.lower()
    if url.scheme!='https':
        raise ValueError('Use an HTTPS platform link')
    if ((host in {'google.com','www.google.com'} and url.path.startswith(('/maps/','/travel/hotels/')))
            or host in {'maps.app.goo.gl','maps.google.com'}
            or (host=='g.page' and url.path)):
        return 'GOOGLE'
    if host in {'facebook.com','www.facebook.com','m.facebook.com','fb.watch'} and url.path not in {'','/'}:
        return 'FACEBOOK'
    if host in {'threads.com','www.threads.com','threads.net','www.threads.net'} and '/post/' in url.path:
        return 'THREADS'
    raise ValueError('Only Google review, Facebook and Threads links are supported')


def google_review_share_link(value):
    message = 'Copy the link from Share on the individual Google review.'
    if not isinstance(value, str) or len(value) > 2000:
        raise ValueError(message)
    value = value.strip()
    try:
        platform = public_link_platform(value)
    except ValueError:
        raise ValueError(message) from None
    url = urlsplit(value)
    if platform == 'GOOGLE' and (
        (url.netloc.lower() == 'maps.app.goo.gl' and re.fullmatch(r'/[A-Za-z0-9_-]+/?', url.path))
        or (url.netloc.lower() in {'www.google.com', 'google.com', 'maps.google.com'}
            and (url.path.startswith('/maps/reviews/')
                or re.fullmatch(r'/maps/contrib/\d+/place/[A-Za-z0-9_-]+(?:/.*)?', url.path)))
    ):
        return value
    raise ValueError(message)


def read_source(source):
    platform,resource=source['platform'],source['resource']
    token=get_value('BELIVE_'+platform+'_TOKEN','')
    if not token:raise RuntimeError('CONNECTOR_NOT_CONFIGURED')
    window=_collection_window(source)
    if platform=='GOOGLE':
        result=request_json('https://mybusiness.googleapis.com/v4/'+resource+'/reviews?'+urlencode({'pageSize':25,'orderBy':'updateTime desc'}),token)
        rows=[]
        for item in result.get('reviews',[])[:25]:
            updated=_source_datetime(item.get('updateTime'));created=_source_datetime(item.get('createTime'))
            effective=updated or created
            if not item.get('comment') or effective is None or not window[0]<=effective<=window[1]:continue
            row={'id':resource+'/'+item['reviewId'],'text':item['comment']}
            if created:row['source_created_at']=item['createTime']
            if updated:row['source_updated_at']=item['updateTime']
            rows.append(row)
        return rows
    if platform=='FACEBOOK':
        version=get_value('BELIVE_FACEBOOK_VERSION','')
        if not re.fullmatch(r'v\d+\.\d+',version):raise RuntimeError('FACEBOOK_VERSION_REQUIRED')
        return _facebook_source(source,token,version,window)
    if resource.endswith('/threads'):
        result=request_json(THREADS_API+resource+'?'+urlencode({'fields':'id,text,permalink,timestamp','limit':THREADS_POST_LIMIT}),token)
        rows=[]
        for post in _threads_data(result)[:THREADS_POST_LIMIT]:
            post_id=post.get('id')
            if not isinstance(post_id,str) or not re.fullmatch(r'[0-9]+',post_id):
                raise ValueError('Invalid Threads post identifier')
            if not _recent(post.get('timestamp'),window):continue
            replies=request_json(THREADS_API+post_id+'/replies?'+urlencode({'fields':'id,text,permalink,timestamp,is_reply_owned_by_me,username,root_post,replied_to','limit':THREADS_REPLY_LIMIT}),token)
            rows.extend(row for item in _threads_data(replies)[:THREADS_REPLY_LIMIT]
                        if (row:=_threads_reply(item,source,window,post_id)))
        return rows
    result=request_json(THREADS_API+resource+'?'+urlencode({'fields':'id,text,permalink,timestamp,is_reply_owned_by_me,username,root_post,replied_to','limit':THREADS_REPLY_LIMIT}),token)
    # Older single-post sources retain their IDs and duplicate behaviour.
    return [row for item in _threads_data(result)[:THREADS_REPLY_LIMIT]
            if (row:=_threads_reply(item,source,window,resource.rsplit('/',1)[0]))]

def _edge_id(value):
    value=value.get('id') if isinstance(value,dict) else value
    return value if isinstance(value,str) and re.fullmatch(r'\d+(?:_\d+)*',value) else None


def _public_author_key(platform,item):
    if not isinstance(item,dict):return None
    if platform=='FACEBOOK':
        value=_edge_id(item.get('from'))
        return 'FACEBOOK:'+value if value and value.isdigit() else None
    value=item.get('username')
    return 'THREADS:'+value.casefold() if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.]{1,60}',value) else None


def _followup_anchors(source,anchors):
    platform=source['platform'];resource=source['resource'];selected=[];counts={}
    for anchor in list(anchors)[:FOLLOWUP_CASE_LIMIT]:
        if not isinstance(anchor,dict) or anchor.get('test_only'):continue
        original=_edge_id(anchor.get('source_id'));root=_edge_id(anchor.get('platform_root_id') or anchor.get('parent_source_id'))
        case_id=anchor.get('case_id');author=anchor.get('source_author_key','')
        if not isinstance(author,str):continue
        if not original or not root or original==root or not isinstance(case_id,str) or not 1<=len(case_id)<=120:continue
        if platform=='THREADS':
            if not original.isdigit() or not root.isdigit() or not re.fullmatch(r'THREADS:[a-z0-9_.]{1,60}',author):continue
            if resource.endswith('/replies') and resource.split('/')[0]!=root:continue
        else:
            if not re.fullmatch(r'FACEBOOK:\d+',author):continue
            if resource.endswith('/comments') and resource.rsplit('/',1)[0]!=root:continue
        receipts=anchor.get('public_reply_ids',[])
        if not isinstance(receipts,list):continue
        receipts=[value for value in receipts[:FOLLOWUP_RECEIPT_LIMIT] if _edge_id(value) and (platform!='THREADS' or value.isdigit()) and value!=original]
        prior=anchor.get('followup_ids',[])
        prior=[value for value in prior[:FOLLOWUP_ITEM_LIMIT] if _edge_id(value) and (platform!='THREADS' or value.isdigit())] if isinstance(prior,list) else []
        hashes=anchor.get('followup_hashes',{})
        hashes={key:value for key,value in hashes.items() if key in prior and isinstance(value,str) and re.fullmatch(r'[a-f0-9]{64}',value)} if isinstance(hashes,dict) else {}
        selected.append({**anchor,'source_id':original,'platform_root_id':root,'public_reply_ids':receipts,'followup_ids':prior,'followup_hashes':hashes})
        counts[original]=counts.get(original,set())|{case_id}
    # Never choose between two case bindings for the same public customer item.
    return [a for a in selected if len(counts[a['source_id']])==1]


def _followup_get(base,target,fields,token,**query):
    response=request_json(base+target+'?'+urlencode({'fields':fields,**query}),token)
    if not isinstance(response,dict) or response.get('error'):raise ValueError('FOLLOWUP_READ_FAILED')
    return response


def _followup_nodes(items,platform):
    nodes={};conflicts=set()
    for item in items:
        if not isinstance(item,dict):continue
        identity=_edge_id(item.get('id'))
        if not identity or (platform=='THREADS' and not identity.isdigit()):continue
        if identity in nodes and nodes[identity]!=item:conflicts.add(identity)
        else:nodes[identity]=item
    return {key:value for key,value in nodes.items() if key not in conflicts}


def _followup_parent(item,platform):
    return _edge_id(item.get('parent' if platform=='FACEBOOK' else 'replied_to'))


def _in_customer_branch(identity,nodes,original,platform,root,trusted_ends=()):
    visited=set()
    while identity!=original:
        if identity in visited or len(visited)>=FOLLOWUP_ITEM_LIMIT*(FOLLOWUP_RECEIPT_LIMIT+1):return False
        visited.add(identity);item=nodes.get(identity)
        if not item:return False
        if platform=='THREADS' and (_edge_id(item.get('root_post'))!=root or item.get('is_reply') is not True):return False
        identity=_followup_parent(item,platform)
        if not identity:return False
        if identity in trusted_ends:return True
    return True


def _followup_row(anchor,item,platform,company_key,window,nodes):
    original=anchor['source_id'];identity=_edge_id(item.get('id'));root=anchor['platform_root_id']
    author=_public_author_key(platform,item);time_key='created_time' if platform=='FACEBOOK' else 'timestamp'
    text=item.get('message' if platform=='FACEBOOK' else 'text')
    if (not identity or identity==original or identity in anchor['public_reply_ids']
            or author!=anchor['source_author_key'] or author==company_key
            or item.get('is_reply_owned_by_me') is True or item.get('is_private') is True
            or item.get('hide_status') in {'HIDDEN','COVERED','BLOCKED','RESTRICTED'}
            or not isinstance(text,str) or not 1<=len(text.strip())<=6000
            or not _recent(item.get(time_key),window)
            or not _in_customer_branch(identity,nodes,original,platform,root,anchor['followup_ids'])):
        return None
    row={'case_id':anchor['case_id'],'id':identity,'text':text,'platform':platform,
         'parent_source_id':_followup_parent(item,platform),'conversation_root_id':original,
         'platform_root_id':root,'source_author_key':author,'source_created_at':item[time_key][:80],
         'provider_verified':True}
    if platform=='FACEBOOK':
        link=facebook_permalink_url(item.get('permalink_url'),comment=True)
    else:link=_threads_item(item).get('public_url')
    if link:row['public_url']=link
    return row


def _parent_first_followups(anchor,candidates,receipts):
    known={anchor['source_id'],*receipts,*anchor['followup_ids']};ordered=[]
    pending=sorted(candidates,key=lambda row:(_source_datetime(row['source_created_at']),row['id']))
    while pending:
        ready=next((row for row in pending if row['parent_source_id'] in known),None)
        if ready is None:break
        known.add(ready['id']);pending.remove(ready)
        if anchor['followup_hashes'].get(ready['id'])!=digest(redact(ready['text'].strip())):ordered.append(ready)
    return ordered


def _fair_followups(rows):
    # Interleave cases without moving any child ahead of its own accepted parent.
    groups={};selected=[]
    for row in rows:groups.setdefault(row['case_id'],[]).append(row)
    while len(selected)<FOLLOWUP_ITEM_LIMIT and any(groups.values()):
        for group in groups.values():
            if group:selected.append(group.pop(0))
            if len(selected)==FOLLOWUP_ITEM_LIMIT:break
    return selected


def read_followups(source,anchors):
    """Read a bounded continuation of already bound customer items; never follow API paging URLs."""
    platform=source.get('platform');resource=source.get('resource','')
    if platform not in {'FACEBOOK','THREADS'}:return []
    if source.get('authorised') is not True or source.get('enabled') is not True:
        raise ValueError('FOLLOWUP_SOURCE_NOT_AUTHORISED')
    pattern=r'\d+/(?:threads|replies)' if platform=='THREADS' else r'(?:\d+/feed|\d+(?:_\d+)*/comments)'
    if not re.fullmatch(pattern,resource):raise ValueError('FOLLOWUP_SOURCE_NOT_AUTHORISED')
    selected=_followup_anchors(source,anchors)
    if not selected:return []
    token=get_value('BELIVE_'+platform+'_TOKEN','')
    if not token:raise RuntimeError('CONNECTOR_NOT_CONFIGURED')
    window=_collection_window(source)
    if platform=='FACEBOOK':
        version=get_value('BELIVE_FACEBOOK_VERSION','')
        if not re.fullmatch(r'v\d+\.\d+',version):raise RuntimeError('FACEBOOK_VERSION_REQUIRED')
        base='https://graph.facebook.com/'+version+'/'
    else:base=THREADS_API
    profile=_followup_get(base,'me','id,username' if platform=='THREADS' else 'id',token)
    company_id=_edge_id(profile.get('id'));company_key=('FACEBOOK:'+company_id if company_id and platform=='FACEBOOK' else _public_author_key('THREADS',profile))
    if not company_id or not company_id.isdigit() or not company_key:raise ValueError('FOLLOWUP_ACCOUNT_NOT_VERIFIED')
    if resource.endswith(('/feed','/threads')) and resource.split('/')[0]!=company_id:
        raise ValueError('FOLLOWUP_ACCOUNT_MISMATCH')
    roots={};conversations={};rows=[];seen=set();failed_count=0
    for anchor in selected:
        try:
            original=anchor['source_id'];root=anchor['platform_root_id']
            if root not in roots:
                metadata=_followup_get(base,root,'id,from' if platform=='FACEBOOK' else 'id,owner',token)
                roots[root]=metadata.get('id')==root and _edge_id(metadata.get('from' if platform=='FACEBOOK' else 'owner'))==company_id
            if not roots[root]:continue
            fields='id,from,parent,is_private' if platform=='FACEBOOK' else 'id,username'
            current=_followup_get(base,original,fields,token)
            if current.get('id')!=original or _public_author_key(platform,current)!=anchor['source_author_key'] or anchor['source_author_key']==company_key:continue
            if platform=='FACEBOOK':
                if current.get('is_private') is True or (_edge_id(current.get('parent')) and _edge_id(current['parent'])!=root):continue
                items=[];verified_receipts=[]
                response=_followup_get(base,original+'/comments','id,message,from,parent,created_time,permalink_url,is_private',token,
                                       limit=FOLLOWUP_ITEM_LIMIT,filter='stream',order='reverse_chronological')
                items.extend(_facebook_data(response)[:FOLLOWUP_ITEM_LIMIT])
                # Only confirmed own reply IDs from this case can expand the explicit read scope.
                for receipt_id in anchor['public_reply_ids']:
                    receipt=_followup_get(base,receipt_id,'id,from,parent',token)
                    if receipt.get('id')!=receipt_id or _public_author_key(platform,receipt)!=company_key or _edge_id(receipt.get('parent'))!=original:continue
                    verified_receipts.append(receipt_id)
                    items.append(receipt)
                    response=_followup_get(base,receipt_id+'/comments','id,message,from,parent,created_time,permalink_url,is_private',token,
                                           limit=FOLLOWUP_ITEM_LIMIT,filter='stream',order='reverse_chronological')
                    items.extend(_facebook_data(response)[:FOLLOWUP_ITEM_LIMIT])
            else:
                if root not in conversations:
                    response=_followup_get(base,root+'/conversation','id,text,username,permalink,timestamp,root_post,replied_to,is_reply,is_reply_owned_by_me,hide_status',token,
                                           limit=FOLLOWUP_ITEM_LIMIT,reverse='true')
                    conversations[root]=_threads_data(response)[:FOLLOWUP_ITEM_LIMIT]
                items=conversations[root]
            nodes=_followup_nodes(items,platform)
            if platform=='THREADS':
                verified_receipts=[identity for identity in anchor['public_reply_ids'] if identity in nodes
                                   and _public_author_key(platform,nodes[identity])==company_key
                                   and _in_customer_branch(identity,nodes,original,platform,root,anchor['followup_ids'])]
            # Current contradictory metadata cannot keep an older author/root binding alive.
            anchor=dict(anchor,followup_ids=[identity for identity in anchor['followup_ids'] if identity not in nodes
                        or (_public_author_key(platform,nodes[identity])==anchor['source_author_key']
                            and (platform!='THREADS' or _edge_id(nodes[identity].get('root_post'))==root))])
            candidates=[]
            for identity,item in nodes.items():
                row=_followup_row(anchor,item,platform,company_key,window,nodes)
                if row:candidates.append(row)
            for row in _parent_first_followups(anchor,candidates,verified_receipts):
                identity=row['id']
                if (anchor['case_id'],identity) not in seen:
                    seen.add((anchor['case_id'],identity));rows.append(row)
        except Exception:
            # A removed or unreadable item must not starve the remaining selected cases.
            failed_count+=1
    selected_rows=_fair_followups(rows)
    if failed_count:raise FollowupReadFailure(selected_rows,failed_count)
    return selected_rows

def scan_interval(store,db):
    settings=store.all(db,'source_schedule')
    return settings[0]['minutes'] if settings else 15


def _source_metadata(service,db,case,item):
    evidence={k:item[k] for k in ('public_url','source_created_at','source_updated_at','parent_source_id',
                                'parent_public_url','public_source_kind','test_only','source_author_type') if item.get(k)}
    if evidence and any(case.get(k)!=v for k,v in evidence.items()):
        case.update(evidence);case['revision']+=1
        service.store.put(db,'case',case)
        service.store.event(db,case['id'],'API_SOURCE_LINKED','Original API source link and timestamp retained')


def _claim_threads_test(service,source,item):
    """Consume against current configuration before intake, while the caller holds its lock."""
    from belive.store import digest,redact
    with service.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current=service.store.get(db,'source',source['id'])
        expiry=_source_datetime(current.get('own_reply_test_expires_at'))
        window=_collection_window(current)
        if (current.get('platform')!='THREADS' or current.get('resource')!=source['resource']
                or not current.get('enabled') or current.get('authorised') is not True
                or current.get('own_reply_test_id')!=item['id'] or current.get('own_reply_test_used_at')
                or current.get('own_reply_test_expires_at')!=source.get('own_reply_test_expires_at')
                or expiry is None or not window[1]<expiry<=window[1]+timedelta(hours=1)
                or not _recent(item.get('source_created_at'),window)
                or item.get('source_author_type')!='CONNECTED_ACCOUNT'
                or item.get('public_source_kind')!='THREADS_OWN_REPLY_TEST'
                or not isinstance(item.get('text'),str) or not re.search(r'\bBELIVE TEST\b',item['text'],re.I)):
            return False
        cases=service.store.all(db,'case')
        receipts={c.get('public_reply',{}).get('receipt_id') for c in cases
                  if (c.get('public_reply',{}).get('platform') or c.get('platform'))=='THREADS'
                  and c.get('public_reply',{}).get('status')=='POSTED'}
        receipts|={a.get('result',{}).get('receipt_id') for a in service.store.all(db,'public_reply_attempt')
                   if a.get('result',{}).get('platform')=='THREADS' and a.get('result',{}).get('status')=='POSTED'}
        if item['id'] in receipts:return False
        current['own_reply_test_used_at']=now()
        current['own_reply_test_claim_hash']=digest(redact(item['text'].strip()))
        current['own_reply_test_claim_resource']=current['resource']
        current['own_reply_test_claim_expires_at']=current['own_reply_test_expires_at']
        service.store.put(db,'source',current)
        service.store.event(db,source['id'],'THREADS_TEST_EXCEPTION_CLAIMED',
                            'Exact labelled own-account test reply reserved once before intake')
    return True


def _claim_public_test(service,source,item):
    """Reserve one operator-registered provider item before its first immutable intake."""
    from belive.store import digest,redact
    with service.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current=service.store.get(db,'source',source['id']);registration=current.get('public_test') or {}
        expiry=_source_datetime(registration.get('expires_at'));window=_collection_window(current)
        text=item.get('text');fingerprint=digest(redact(text.strip())) if isinstance(text,str) else ''
        if (current.get('platform')!='FACEBOOK' or current.get('resource')!=source['resource']
                or not current.get('enabled') or current.get('authorised') is not True
                or registration!=source.get('public_test') or current.get('public_test_used_at')
                or expiry is None or not window[1]<expiry<=window[1]+timedelta(hours=1)
                or item.get('id')!=registration.get('comment_id') or item.get('provider_verified') is not True
                or item.get('parent_source_id')!=registration.get('parent_id')
                or item.get('platform_root_id')!=registration.get('parent_id')
                or item.get('source_author_key')!=registration.get('author_key')
                or not fingerprint or fingerprint!=registration.get('text_sha256')
                or not _recent(item.get('source_created_at'),window)
                or db.execute('SELECT 1 FROM sources WHERE platform=? AND source_id=?',('FACEBOOK',item['id'])).fetchone()):
            return False
        current['public_test_used_at']=now()
        current['public_test_claim']={'comment_id':item['id'],'text_sha256':fingerprint,'resource':current['resource'],
            'registration_hash':digest(json.dumps(registration,sort_keys=True))}
        service.store.put(db,'source',current)
        service.store.event(db,source['id'],'PUBLIC_TEST_RESERVED','Exact labelled Facebook test comment reserved before intake; no platform reply sent')
    return True


def _same_collection_scope(current, selected):
    return (current.get('authorised') is True and current.get('enabled') is True
            and all(current.get(k)==selected.get(k) for k in ('platform','resource','lookback_days')))


def scan(service,source_id):
    from belive.service import due
    from belive import public_followups
    with service.store.connect() as db:source=service.store.get(db,'source',source_id)
    if not source['enabled']:raise ValueError('Resume checks for the selected source before scanning')
    if source.get('authorised') is not True:raise ValueError('Confirm source authorisation before scanning')
    rows=[]
    try:
        with credential_scope(service.store.path):rows=read_source(source)
        from belive.store import digest,redact
        account_mode=source['platform']=='THREADS' and source['resource'].endswith('/threads')
        facebook_feed=source['platform']=='FACEBOOK' and source['resource'].endswith('/feed')
        deferred_count=0
        with service.lock,service.store.connect() as db:
            # A slow read may finish after an operator paused or reconfigured the source.
            if not _same_collection_scope(service.store.get(db,'source',source_id),source):return []
            cases=service.store.all(db,'case');before_ids={c['id'] for c in cases}
            if source['platform'] in {'FACEBOOK','THREADS'}:
                own_ids={c.get('public_reply',{}).get('receipt_id') for c in cases
                         if (c.get('public_reply',{}).get('platform') or c.get('platform'))==source['platform']
                         and c.get('public_reply',{}).get('status')=='POSTED'}
                own_ids|={a.get('result',{}).get('receipt_id') for a in service.store.all(db,'public_reply_attempt')
                          if a.get('result',{}).get('platform')==source['platform']
                          and a.get('result',{}).get('status')=='POSTED'}
                rows=[item for item in rows if item['id'] not in own_ids]
            by_version={version:case for case in cases for version in case.get('source_versions',[])}
            for item in rows:
                if item.get('test_only'):continue
                text=item.get('text','')
                if not isinstance(text,str) or not 10<=len(text.strip())<=6000:continue
                known=db.execute('SELECT id FROM sources WHERE platform=? AND source_id=? AND hash=?',
                                 (source['platform'],item['id'],digest(redact(text.strip())))).fetchone()
                if known and known[0] in by_version:
                    _source_metadata(service,db,by_version[known[0]],item)
                    public_followups.enrich_original(service,db,source,by_version[known[0]],item)
            seen_count=len(rows)
            if account_mode or facebook_feed:
                # Process unseen immutable versions first; existing replies must not fill the import cap.
                unique={}
                for item in rows:
                    text=item.get('text','')
                    if not isinstance(text,str) or not 10<=len(text.strip())<=6000:continue
                    fingerprint=digest(redact(text.strip()))
                    known=db.execute('SELECT id FROM sources WHERE platform=? AND source_id=? AND hash=?',
                                      (source['platform'],item['id'],fingerprint)).fetchone()
                    prior=by_version.get(known['id']) if known else None
                    if not known or (facebook_feed and prior and prior.get('description')!=redact(text.strip())):
                        unique[(item['id'],fingerprint)]=item
                pending=sorted(unique.values(),key=lambda item:(item.get('source_created_at',''),item['id']))
                limit=FACEBOOK_IMPORT_LIMIT if facebook_feed else THREADS_IMPORT_LIMIT
                rows=pending[:limit]
                deferred_count=max(0,len(pending)-len(rows))
        results=[];edit_conflicts=0;updated_count=0
        for item in rows:
            registered_test=bool(source.get('public_test') and item['id']==source['public_test'].get('comment_id'))
            title='[TEST] Public tenant feedback' if registered_test else 'TEST ONLY — Public tenant feedback' if item.get('test_only') else 'Public tenant feedback'
            p={'title':title,'description':item['text'],'platform':source['platform'],'source_id':item['id']}
            if not isinstance(p['description'],str) or not 10<=len(p['description'].strip())<=6000:continue
            # Content hash distinguishes immutable edits while duplicate polls reuse results.
            with service.lock:
                with service.store.connect() as db:
                    if not _same_collection_scope(service.store.get(db,'source',source_id),source):
                        return list(dict.fromkeys(results))
                if source['platform']=='FACEBOOK' and not item.get('test_only'):
                    with service.store.connect() as db:
                        db.execute('BEGIN IMMEDIATE')
                        edit=service.update_public_source(db,source,item)
                        if edit.get('handled') and edit.get('case'):
                            _source_metadata(service,db,edit['case'],item)
                    if edit.get('handled'):
                        if edit.get('conflict'):edit_conflicts+=1
                        elif edit.get('case'):
                            results.append(edit['case']['id'])
                            if edit.get('changed'):updated_count+=1
                        continue
                if registered_test:
                    if not _claim_public_test(service,source,item):continue
                    p['_public_test_source']=source_id
                if item.get('test_only') and not _claim_threads_test(service,source,item):continue
                if item.get('test_only'):p['_own_reply_test_source']=source_id
                try:
                    c=service.command('intake',p,'scan-'+digest(json.dumps(p,sort_keys=True)))
                except Exception:
                    if item.get('test_only'):
                        with service.store.connect() as db:
                            service.store.event(db,source_id,'THREADS_TEST_INTAKE_FAILED',
                                                'Reserved test intake failed; exception remains consumed and requires a new explicit registration')
                    raise
                if any(item.get(k) for k in ('public_url','source_created_at','source_updated_at','parent_source_id','parent_public_url','public_source_kind')):
                    with service.store.connect() as db:
                        current_case=service.store.get(db,'case',c['id'])
                        _source_metadata(service,db,current_case,item)
                        public_followups.enrich_original(service,db,source,current_case,item)
                        if c['id'] not in before_ids and c['id'] not in results and source.get('auto_reply_simple'):
                            from belive.simple_auto import remember_source
                            remember_source(service, db, source, current_case)
            results.append(c['id'])
        with service.lock,service.store.connect() as db:
            anchors=public_followups.anchors(service,db,source)
            current_source=service.store.get(db,'source',source_id)
        if not _same_collection_scope(current_source,source):return list(dict.fromkeys(results))
        anchors.sort(key=lambda anchor:anchor['case_id'])
        cursor=current_source.get('followup_cursor',0)
        if type(cursor) is not int or cursor<0:cursor=0
        selected=(anchors[cursor%len(anchors):]+anchors[:cursor%len(anchors)])[:FOLLOWUP_CASE_LIMIT] if anchors else []
        followups=[];changed_followups=0
        try:
            partial=False
            with credential_scope(service.store.path):
                try:followups=read_followups(source,selected)
                except FollowupReadFailure as exc:
                    followups=exc.rows;partial=True
            for item in followups:
                with service.lock,service.store.connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    if not _same_collection_scope(service.store.get(db,'source',source_id),source):
                        return list(dict.fromkeys(results))
                    linked=public_followups.record(service,db,source,item)
                if linked['changed']:
                    changed_followups+=1
                    if linked['needs_assessment']:results.append(linked['case_id'])
            source.update(followup_status='PARTIAL' if partial else 'COMPLETED',
                          followup_error='PUBLIC_FOLLOWUP_READ_FAILED' if partial else '',
                          followup_cursor=(cursor+len(selected))%len(anchors) if anchors else 0)
            if partial:
                with service.store.connect() as db:
                    service.store.event(db,source_id,'PUBLIC_FOLLOWUP_SCAN_PARTIAL',
                                        'Available customer replies retained; some selected conversations could not be checked.')
        except Exception:
            # A nested read must not hide successful initial imports or prevent their assessment.
            source.update(followup_status='FAILED',followup_error='PUBLIC_FOLLOWUP_READ_FAILED')
            with service.store.connect() as db:
                service.store.event(db,source_id,'PUBLIC_FOLLOWUP_SCAN_FAILED',
                                    'Initial collection is retained. Nested customer replies could not all be checked; the next scan can retry.')
        source.update(last_followup_count=changed_followups,last_followup_seen_count=len(followups))
        source.update(status='PARTIAL' if edit_conflicts else 'COMPLETED',error='PUBLIC_SOURCE_EDIT_REVIEW_REQUIRED' if edit_conflicts else '',last_scan=now(),last_count=len(set(results)),
                      last_seen_count=seen_count,last_new_count=len(set(results)-before_ids),last_updated_count=updated_count,last_deferred_count=deferred_count)
    except Exception as exc:
        source.update(status='FAILED',error=str(exc) if str(exc) in {'CONNECTOR_NOT_CONFIGURED','FACEBOOK_VERSION_REQUIRED'} else 'CONNECTOR_READ_FAILED',last_scan=now(),last_count=0,
                      last_seen_count=0,last_new_count=0,last_updated_count=0,last_deferred_count=0,last_followup_count=0,last_followup_seen_count=0)
        results=[]
    with service.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current=service.store.get(db,'source',source_id)
        if _same_collection_scope(current,source):
            for field in ('status','error','last_scan','last_count','last_seen_count','last_new_count','last_updated_count','last_deferred_count',
                          'last_followup_count','last_followup_seen_count','followup_cursor'):
                if field not in source:continue
                current[field]=source[field]
            for field in ('followup_status','followup_error'):
                if field in source:current[field]=source[field]
            current['next_scan']=due(scan_interval(service.store,db))
            service.store.put(db,'source',current)
            service.store.event(db,source_id,'SOURCE_SCAN_'+source['status'],source.get('error') or str(len(set(results)))+' source results recorded')
    return list(dict.fromkeys(results))

def deliver(service,message_id):
    from belive.service import support_notification
    with service.lock,service.store.connect() as db:
        item=service.store.get(db,'outbox',message_id)
        if not support_notification(item):raise ValueError('Notification is outside tenant complaint support')
        if item['status']!='APPROVED':raise ValueError('Delivery requires an approved message that has not been attempted')
        url=get_value('BELIVE_NOTIFICATION_URL','',service.store.path);secret=get_value('BELIVE_NOTIFICATION_SECRET','',service.store.path)
        parsed=urlsplit(url)
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or not secret:
            raise ValueError('Configure an HTTPS notification gateway and signing secret first')
        item['status']='SENDING';service.store.put(db,'outbox',item)
        service.store.event(db,item['entity'],'DELIVERY_ATTEMPT',item['id'])
    payload={k:item[k] for k in ('id','entity','kind','text','target')}
    raw=json.dumps(payload).encode();signature=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
    try:
        response=request_json(url,payload=payload,headers={'Idempotency-Key':item['id'],'X-BeLive-Signature':signature})
        if response.get('idempotency_key')!=item['id'] or response.get('status')!='delivered' or not isinstance(response.get('receipt_id'),str):
            raise ValueError('UNCERTAIN_RECEIPT')
        item.update(status='DELIVERED',outcome=bounded(response['receipt_id'],1,200))
    except Exception:
        item.update(status='UNKNOWN',outcome='Delivery could not be confirmed. Check the gateway; do not retry automatically.')
    with service.lock,service.store.connect() as db:
        service.store.put(db,'outbox',item);service.store.event(db,item['entity'],'DELIVERY_'+item['status'],item['id'])
    return item
