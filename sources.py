"""Read-only public GitHub API and quota-checked Zhihu search."""
import base64
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

import zhihu


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def request(url, params=None, headers=None):
    req=Request(url+('?' + urlencode(params) if params else ''),headers={
        'User-Agent':'source-scout/0.2',**(headers or {})})
    try:
        with build_opener(NoRedirect).open(req,timeout=18) as r:
            return json.load(r)
    except HTTPError as exc:
        raise RuntimeError(f'{req.host} HTTP {exc.code}，请检查可见性、授权或限额') from None
    except (URLError,TimeoutError,ValueError):
        raise RuntimeError(f'{req.host} 网络或返回格式异常') from None


def gh_id(value):
    if value.startswith('gh:'):
        value=value[3:]
    if value.startswith('https://'):
        u=urlsplit(value)
        if u.netloc!='github.com':raise ValueError('仅支持 github.com')
        value=u.path.strip('/')
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+(?:/issues/[1-9][0-9]*)?',value) or value.split('/')[1] in ('.','..'):
        raise ValueError('请使用 owner/repo 或 owner/repo/issues/编号')
    return 'gh:'+value.lower()


def link(key):
    if key.startswith('gh:'):return 'https://github.com/'+gh_id(key)[3:]
    if key.startswith('zh:topic:'):return 'https://www.zhihu.com/question/'+key.split(':')[-1]
    return zhihu.link(key)


def gh_get(path,params=None):
    return request('https://api.github.com/'+path,params,{'Accept':'application/vnd.github+json'})


def github_search(term,issues,sort,limit,new_only):
    kind='issues' if issues else 'repositories'
    if issues:term+=' is:issue'
    order={'latest':'created' if issues else 'updated','stars':'stars','comments':'comments'}
    if (sort=='stars' and issues) or (sort=='comments' and not issues):
        raise ValueError('stars 只能用于仓库，comments 只能用于 Issues')
    size=min(100,max(limit,30) if new_only else limit)
    params={'q':term,'per_page':size}
    if sort and sort!='default':params['sort']=order[sort]
    for page in range(1,1+min(7,(200+size-1)//size)):
        data=gh_get('search/'+kind,dict(params,page=page))
        for item in data['items']:
            if 'pull_request' in item:continue
            key=gh_id(item['html_url'])
            if issues:
                yield key,item['title'],(item.get('user') or {}).get('login',''),(item.get('body') or '')[:1500]
            else:
                yield key,item['full_name'],item['owner']['login'],item.get('description') or ''
        if len(data['items'])<size or page*size>=min(data['total_count'],200):break
        time.sleep(1)


def github_read(key,count):
    path='repos/'+gh_id(key)[3:]
    if '/issues/' in path:
        item=gh_get(path)
        if 'pull_request' in item:raise ValueError('该地址是 Pull Request')
        comments=[]
        if count and item.get('comments'):
            comments=[x.get('body') or '' for x in gh_get(path+'/comments',{'per_page':count})]
        return item['title'],(item.get('user') or {}).get('login',''),item.get('body') or '',comments
    file=gh_get(path+'/readme')
    if file.get('encoding')!='base64':raise RuntimeError('README 格式不支持')
    body=base64.b64decode(file['content']).decode('utf-8',errors='replace')
    return key[3:],key[3:].split('/')[0],body,[]


def zh_get(path,params,secret):
    payload=request('https://developer.zhihu.com/api/v1/'+path,params,{
        'Authorization':'Bearer '+secret,'X-Request-Timestamp':str(int(time.time()))})
    if str(payload.get('Code'))!='0':
        raise RuntimeError('知乎 API 拒绝请求，错误码 '+str(payload.get('Code')))
    return payload['Data']


def quota(secret):
    rows=zh_get('quota',{'APIIDs':'zhihu_search'},secret)
    matches=[x.get('RemainingQuota') for x in rows if x.get('APIID')=='zhihu_search']
    if len(matches)!=1 or type(matches[0]) is not int:raise RuntimeError('免费额度未知，停止调用')
    return matches[0]


def zh_search(term,sort,limit,secret):
    if not secret:raise RuntimeError('请在本机设置 ZHIHU_ACCESS_SECRET 或使用 --ask-secret')
    remaining=quota(secret)
    print('知乎搜索调用前剩余免费次数',remaining)
    if remaining<2:raise RuntimeError('免费额度不足，已停止')
    params={'Query':term,'Count':min(limit,10)}
    if sort and sort!='default':
        params['SortBy']={'likes':'VoteUpCount:desc','comments':'CommentCount:desc','latest':'CreateTime:desc'}[sort]
    for item in zh_get('content/zhihu_search',params,secret)['Items']:
        url=item.get('Url') or ''
        try:key=zhihu.normalize(url)
        except ValueError:
            u=urlsplit(url)
            match=re.fullmatch('/question/([0-9]+)/?',u.path)
            if not match or u.netloc!='www.zhihu.com' or u.scheme!='https':continue
            key='zh:topic:'+match[1]
        yield key,item.get('Title') or key,item.get('AuthorName') or '',item.get('ContentText') or ''
