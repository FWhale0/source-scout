"""Local research index. Only normalized IDs and visible text are stored."""
import argparse, hashlib, json, os, re, sqlite3, sys
from pathlib import Path
from browser import tab, HOME
import zhihu, sources

def valid(s):
    return bool(re.fullmatch('[a-zA-Z0-9]{16,40}',s or ''))

def clean(s):
    return re.sub(r'https?://[^\s]+',lambda m:m[0].split('?')[0],s or '')

def db(path):
    con=sqlite3.connect(path,timeout=10)
    con.row_factory=sqlite3.Row
    con.executescript("""
    CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,title TEXT,author TEXT,uid TEXT,body TEXT DEFAULT '',comments TEXT DEFAULT '',ocr TEXT DEFAULT '',fetched TEXT);
    CREATE TABLE IF NOT EXISTS previews(id TEXT PRIMARY KEY,excerpt TEXT,updated TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS hits(topic TEXT,q TEXT,id TEXT,seen TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(topic,q,id));
    CREATE TABLE IF NOT EXISTS routes(id TEXT PRIMARY KEY,q TEXT,ordering TEXT,depth INTEGER);
    CREATE TABLE IF NOT EXISTS marks(topic TEXT,id TEXT,state TEXT,memo TEXT,PRIMARY KEY(topic,id));
    CREATE TABLE IF NOT EXISTS pages(hash TEXT PRIMARY KEY,content TEXT);
    CREATE TABLE IF NOT EXISTS page_scores(hash TEXT PRIMARY KEY,scores TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS note_scores(id TEXT PRIMARY KEY,hashes TEXT NOT NULL);
    CREATE VIRTUAL TABLE IF NOT EXISTS idx USING fts5(id UNINDEXED,content,tokenize='trigram');
    """)
    return con

def index(con,nid):
    r=con.execute("SELECT * FROM notes WHERE id=?",(nid,)).fetchone()
    preview=con.execute('SELECT excerpt FROM previews WHERE id=?',(nid,)).fetchone()
    con.execute("DELETE FROM idx WHERE id=?",(nid,))
    con.execute("INSERT INTO idx VALUES(?,?)",(nid,' '.join(r[k] for k in ('title','author','body','comments','ocr'))+' '+(preview[0] if preview else '')))

def save(con,topic,q,card):
    nid,title,author,uid=card
    new=con.execute("INSERT OR IGNORE INTO notes(id,title,author,uid) VALUES(?,?,?,?)",
                    (nid,clean(title),clean(author),uid if valid(uid) else '')).rowcount
    if uid and uid!=nid and valid(uid):con.execute('UPDATE notes SET uid=? WHERE id=? AND (uid=id OR length(uid)=0)',(uid,nid))
    if new:index(con,nid)
    con.execute("INSERT OR IGNORE INTO hits(topic,q,id) VALUES(?,?,?)",(topic,q,nid))
    return new

def scan(con,ui,args,seek=None):
    seen=set();added=0;stale=0;bottom=False
    ordering=getattr(args,'sort',None) or 'default'
    def done():
        return not seek and ((added if args.new_only else len(seen))>=args.limit or len(seen)>=200)
    for depth in range(args.scroll+1):
        old=len(seen)
        for card in ui.cards():
            if args.term.startswith('author:'):card[3]=args.term[7:]
            nid=card[0]
            if not valid(nid) or nid in seen:continue
            seen.add(nid)
            if seek:
                if nid==seek:
                    args.scroll=depth
                    ui.open_card(nid)
                    return
                continue
            with con:
                new=save(con,args.topic,args.term,card)
                con.execute("INSERT OR REPLACE INTO routes VALUES(?,?,?,?)",(nid,args.term,ordering,depth))
            added+=new
            if new or not args.new_only:print(nid,card[1],card[2],card[3])
            if done():break
        stale=stale+1 if old==len(seen) else 0
        if done() or depth==args.scroll:break
        if stale>=3 and bottom:break
        bottom=ui.scroll()
    if seek:raise RuntimeError("未在本轮找到目标，尝试原关键词或作者主页")
    if not seen:raise RuntimeError("没有可用笔记")
    print(f"本轮 {len(seen)} 新增 {added} 已收录 {len(seen)-added} 滚动 {depth} 排序 {ordering}")

LOW = 0.85
CRITICAL = re.compile(r'[%％‰±×÷=≈≤≥∑√Σ]|\d[.,．]\d|[-−+＋－]\s*\d|\w\s*[/^*]\s*\w|\d\s*(?:bp|倍|万|亿|元|日|季度|年)',re.I)


def review_page(text, scores=None, only=False):
    """Scores describe recognized lines only. Never infer confidence for legacy data."""
    lines=text.splitlines()
    known=bool(scores) and len(scores)==len(lines)
    summary=f'平均分 {sum(scores)/len(scores):.2f}' if known else '未评分'
    flags=[]
    if not text.strip():flags.append('未识别到文字')
    elif len(text.strip())<40:flags.append('文字少，检查漏识别')
    if not known and lines:flags.append('需核对原图')
    output=[]
    low=critical=0
    for i,line in enumerate(lines):
        tags=[]
        if known and scores[i]<LOW:
            tags.append(f'低分 {scores[i]:.4f}')
            low+=1
        if CRITICAL.search(line):
            tags.append('数值或公式')
            critical+=1
        if tags or not only:
            output.append((f'行{i+1} [{"/".join(tags)}] ' if tags else '')+line)
    if low:flags.append(f'{low}行低分')
    if critical:flags.append(f'{critical}行数值或公式')
    if only and not output and flags:output=lines[:2]
    return summary,flags,output


def show_ocr(con,row,only=False):
    record=con.execute('SELECT hashes FROM note_scores WHERE id=?',(row['id'],)).fetchone()
    hashes=json.loads(record[0]) if record else []
    for i,text in enumerate(json.loads(row['ocr'] or '[]')):
        cached=None
        if i<len(hashes):
            cached=con.execute('SELECT scores FROM page_scores JOIN pages USING(hash) WHERE hash=? AND content=?',(hashes[i],text)).fetchone()
        summary,flags,lines=review_page(text,json.loads(cached[0]) if cached else None,only)
        if only and not flags:continue
        print(f'【OCR {i+1}】',summary,' · '.join(flags))
        if lines:print('\n'.join(lines))


def recognize(con,ui,limit):
    engine=None
    pages=[];hashes=[]
    for data in ui.slides(limit):
        key=hashlib.sha256(data).hexdigest()
        if key in hashes:break
        hashes.append(key)
        cached=con.execute('SELECT content FROM pages JOIN page_scores USING(hash) WHERE hash=?',(key,)).fetchone()
        if cached and cached[0]:content=cached[0]
        else:
            if not engine:
                from rapidocr_onnxruntime import RapidOCR
                engine=RapidOCR(intra_op_num_threads=3,inter_op_num_threads=1)
            rows=engine(data)[0] or []
            content=clean('\n'.join(row[1] for row in rows))
            scores=[float(row[2]) for row in rows]
            with con:
                con.execute('INSERT OR REPLACE INTO pages VALUES(?,?)',(key,content))
                con.execute('INSERT OR REPLACE INTO page_scores VALUES(?,?)',(key,json.dumps(scores)))
        pages.append(content)
    return pages,hashes


def fetch(con,a):
    if not valid(a.term):raise RuntimeError("需要笔记 ID")
    row=con.execute("SELECT * FROM notes WHERE id=?",(a.term,)).fetchone()
    if row and row['fetched'] and not a.refresh and not a.replies and a.ocr<=len(json.loads(row['ocr'] or '[]')):
        print("本地缓存");return
    hit=con.execute("SELECT q FROM hits WHERE id=? ORDER BY seen DESC LIMIT 1",(a.term,)).fetchone()
    route=con.execute('SELECT * FROM routes WHERE id=?',(a.term,)).fetchone()
    q=a.query or (route['q'] if route else hit[0] if hit else '')
    if route and q==route['q']:
        if a.sort is None:a.sort=route['ordering']
        if not a.explicit_scroll:a.scroll=max(a.scroll,min(20,route['depth']+2))
    profile=q.startswith('author:') and valid(q[7:])
    with tab('https://www.xiaohongshu.com/user/profile/'+q[7:] if profile else HOME if q else HOME+'/'+a.term) as ui:
        if q:
            if profile:ui.wait("!!document.querySelector('section a.cover')")
            else:
                ui.search(q)
                ui.sort(a.sort or 'default')
            scan(con,ui,a,a.term)
        else:ui.wait("!!document.querySelector('#detail-title,#detail-desc')")
        pages,hashes=recognize(con,ui,a.ocr) if a.ocr else ([],[])
        if a.ocr and not any(pages):print("OCR 未读出文字，需人工复核")
        captured=len(pages)
        if row and pages:
            previous=json.loads(row["ocr"] or "[]")
            if len(pages)<len(previous) and pages==previous[:len(pages)]:
                old=con.execute("SELECT hashes FROM note_scores WHERE id=?",(a.term,)).fetchone()
                if old:hashes.extend(json.loads(old[0])[len(pages):])
                pages=previous
            elif len(pages)<len(previous):
                print("新结果页数较少且内容不一致，保留原缓存")
                pages=[]
        title,body,comments=ui.detail(a.comments,a.replies)
        if row and not comments and row['comments']:
            print('本轮未加载评论，保留上次的评论缓存')
        if not ui.js("location.pathname.endsWith('/%s')"%a.term):raise RuntimeError('页面 ID 不匹配')
        if not title and not body and not ui.js("!!document.querySelector('.swiper-slide-active img')"):raise RuntimeError('正文未加载')

        with con:
            save(con,a.topic,q,[a.term,title,'',''])
            con.execute("""UPDATE notes SET title=coalesce(nullif(?,''),title),body=?,comments=coalesce(nullif(?,''),comments),
                ocr=coalesce(nullif(?,''),ocr),fetched=CURRENT_TIMESTAMP WHERE id=?""",
                (clean(title),clean(body),clean('\n'.join(comments)),json.dumps(pages,ensure_ascii=False) if any(pages) else '',a.term))
            if any(pages):
                con.execute("INSERT OR REPLACE INTO note_scores VALUES(?,?)",(a.term,json.dumps(hashes)))
            if q:con.execute("INSERT OR REPLACE INTO routes VALUES(?,?,?,?)",(a.term,q,a.sort or 'default',a.scroll))
            index(con,a.term)
        print(f"正文 {len(body)} 字，已加载评论 {len(comments)} 条，OCR {captured} 页")

def zh_fetch(con,a,folder):
    row=con.execute('SELECT * FROM notes WHERE id=?',(a.term,)).fetchone()
    if row and row['fetched'] and not a.refresh and not a.html and a.ocr<=len(json.loads(row['ocr'] or '[]')):
        print("本地缓存")
        return
    with zhihu.session(folder,offline=bool(a.html)) as page:
        if a.html:
            zhihu.load_html(page,a.html,a.term)
        else:
            zhihu.navigate(page,zhihu.link(a.term))
            if zhihu.normalize(page.url)!=a.term:raise RuntimeError('知乎页面 ID 不匹配')
        root,body,title,author=zhihu.extract(page,a.term)
        content=clean(body.inner_text())
        pages,hashes=recognize(con,zhihu.Images(page,body),a.ocr) if a.ocr else ([],[])
        comments=zhihu.comments(page,root,a.comments,bool(a.html))
        with con:
            save(con,a.topic,'zhihu:html' if a.html else 'zhihu:read',[a.term,title,author,''])
            con.execute("""UPDATE notes SET title=?, author=coalesce(nullif(?,''),author),
                body=?,comments=coalesce(nullif(?,''),comments),fetched=CURRENT_TIMESTAMP WHERE id=?""",
                (clean(title),clean(author),content,clean(chr(10).join(comments)),a.term))
            if any(pages) and (not row or len(pages)>=len(json.loads(row['ocr'] or '[]'))):
                con.execute('UPDATE notes SET ocr=? WHERE id=?',(json.dumps(pages,ensure_ascii=False),a.term))
                con.execute('INSERT OR REPLACE INTO note_scores VALUES(?,?)',(a.term,json.dumps(hashes)))
            index(con,a.term)
        print(f"知乎正文 {len(content)} 字，读到评论 {len(comments)} 条，OCR {len(pages)} 页")
        if not comments and row and row['comments']:print('保留上次评论缓存')


def api_search(con,a):
    if a.source=='github':
        stream=sources.github_search(a.term,a.issues,a.sort,a.limit,a.new_only)
    else:
        import getpass
        secret=getpass.getpass("知乎 Access Secret: ") if a.ask_secret else os.getenv('ZHIHU_ACCESS_SECRET')
        stream=sources.zh_search(a.term,a.sort,a.limit,secret)
    seen=set()
    added=shown=0
    for key,title,author,excerpt in stream:
        if key in seen:continue
        seen.add(key)
        with con:
            fresh=save(con,a.topic,a.source+':'+a.term,[key,title,author,''])
            if excerpt:
                con.execute('INSERT OR REPLACE INTO previews(id,excerpt) VALUES(?,?)',(key,clean(excerpt)))
                index(con,key)
        added+=fresh
        if fresh or not a.new_only:
            print(key,clean(title),clean(excerpt)[:a.preview] if a.preview else '')
            shown+=1
        if shown>=a.limit or len(seen)>=200:break
    print(f'{a.source} 本轮 {len(seen)} 新增 {added} 已收录 {len(seen)-added}')


def gh_fetch(con,a):
    row=con.execute('SELECT fetched FROM notes WHERE id=?',(a.term,)).fetchone()
    if row and row[0] and not a.refresh:
        print('本地缓存')
        return
    title,author,body,comments=sources.github_read(a.term,a.comments)
    with con:
        save(con,a.topic,'github:read',[a.term,title,author,''])
        con.execute('UPDATE notes SET title=?,author=?,body=?,comments=?,fetched=CURRENT_TIMESTAMP WHERE id=?',
                    (clean(title),clean(author),clean(body),clean(chr(10).join(comments)),a.term))
        index(con,a.term)


def local(con,a):
    sql="""SELECT n.id,n.title,n.author,n.uid,n.fetched,coalesce(m.state,'未标记') state,m.memo
         FROM notes n LEFT JOIN marks m ON n.id=m.id AND m.topic=? WHERE """
    params=[a.topic]
    if len(a.term)>=3:
        sql+="n.id IN (SELECT id FROM idx WHERE idx MATCH ?)"
        params.append('"'+a.term.replace('"','""')+'"')
    else:
        sql+="n.id IN (SELECT id FROM idx WHERE instr(lower(content),lower(?))>0)"
        params.append(a.term)
    if getattr(a,'source',None) in ('zhihu','zhihu-api'):sql+=" AND n.id LIKE 'zh:%'"
    if getattr(a,'source',None)=='github':sql+=" AND n.id LIKE 'gh:%'"
    if getattr(a,'source',None)=='xhs':sql+=" AND n.id NOT LIKE '%:%'"
    if a.unread:sql+=" AND m.state IS NULL"
    if a.author:sql+=" AND n.uid=?";params.append(a.author)
    if a.topic_only:
        sql+=" AND EXISTS(SELECT 1 FROM hits WHERE id=n.id AND topic=?)";params.append(a.topic)
    for r in con.execute(sql+" ORDER BY n.rowid DESC LIMIT ?",[*params,a.limit]):
        print(r['id'],r['title'],r['author'],r['state'],r['memo'] or '')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('cmd',choices=['login','search','author','read','local','mark','show','authors'])
    p.add_argument('term',nargs='?',default='')
    p.add_argument('--source',choices=['xhs','zhihu','zhihu-api','github'])
    p.add_argument('--html',type=Path,help='离线导入已保存的知乎 HTML')
    p.add_argument('--topic' ,default='default')
    p.add_argument('--review-only',action='store_true',help='read/show 仅输出 OCR 待核对内容')
    p.add_argument('--sort',choices=['default','latest','likes','comments','saves','stars'])
    p.add_argument('--replies',type=int,choices=range(6),default=0,help='最多展开几次折叠回复')
    p.add_argument('--query');p.add_argument('--author')
    p.add_argument('--state',choices=['读过','跟进','已验证','跳过'],default='读过')
    p.add_argument('--memo',default='')
    for name in ['new-only','refresh','unread','topic-only']:p.add_argument('--'+name,action='store_true')
    for name,default,cap in [('scroll',None,20),('limit',40,200),('comments',12,60),('ocr',0,30)]:
        p.add_argument('--'+name,type=int,default=default,metavar='N')
    p.add_argument('--issues',action='store_true',help='GitHub Issues 搜索')
    p.add_argument('--ask-secret',action='store_true',help='不回显输入本次知乎 API 密钥')
    p.add_argument('--preview',type=int,default=0,help='打印最多 N 字摘要')
    a=p.parse_args()
    if not 0<=a.preview<=2000:p.error('摘要长度限制为 0 到 2000')
    if a.issues and not (a.cmd=='search' and a.source=='github'):p.error('--issues 仅适用于 GitHub 搜索')
    if a.ask_secret and not (a.cmd=='search' and a.source=='zhihu-api'):p.error('--ask-secret 仅适用于知乎 API 搜索')
    if a.source=='zhihu-api' and a.cmd not in ('local','search'):p.error('API 只返回摘要，使用 show 查看')
    if a.cmd=='search' and not a.term.strip():p.error('请输入搜索词')
    if a.sort=='stars' and a.source!='github':p.error('stars 仅适用于 GitHub')
    if a.source=='zhihu-api' and a.sort=='saves':p.error('不支持收藏排序')
    a.explicit_scroll=a.scroll is not None
    if a.scroll is None:a.scroll=10 if a.new_only else 4
    if a.sort and a.cmd not in ('search','read'):p.error('仅 search/read 支持排序')
    if a.replies and a.cmd!='read':p.error('仅 read 支持展开回复')
    if not (1<=a.limit<=200 and 0<=a.scroll<=20 and 0<=a.comments<=60 and 0<=a.ocr<=30):p.error('范围超限')
    folder=Path(os.getenv('XHS_DATA',Path(__file__).parent/'data'))
    folder.mkdir(parents=True,exist_ok=True)
    con=db(folder/'notes.sqlite')
    if a.cmd in ('read','show','mark'):
        if a.source=='github' or a.term.startswith(('gh:','https://github.com/')):
            if a.source not in (None,'github'):p.error('来源不匹配')
            a.term=sources.gh_id(a.term)
            a.source='github'
        elif a.source=='zhihu' or a.term.startswith(('zh:','https://')):
            if not re.fullmatch('zh:topic:[0-9]+',a.term):a.term=zhihu.normalize(a.term)
            if a.source=='xhs':p.error('来源不匹配')
            a.source='zhihu'
            if a.term.startswith('zh:topic:') and a.cmd=='read':p.error('问题请用 show 查看摘要，read 需要单条回答')
    if a.source=='github' and (a.cmd in ('author','authors') or a.replies or a.ocr or a.query or a.sort in ('likes','saves')):
        p.error('GitHub 支持仓库、Issues、README 和本地检索')
    if a.html and (a.cmd!='read' or a.source!='zhihu' or a.ocr):p.error('离线 HTML 仅适用于知乎 read，不加载外部图片')
    if a.cmd=='login' and a.source!='zhihu':p.error('请使用 login --source zhihu')
    if a.source=='zhihu' and (a.cmd in ('author','authors') or a.replies or a.sort or a.query):
        p.error('知乎暂不支持作者追踪、回复展开或排序覆盖')
    if a.cmd=='login':
        with zhihu.session(folder,login=True) as page:
            page.goto(zhihu.BASE,wait_until='domcontentloaded')
            print('请在独立 Edge 窗口内登录，完成后关闭该标签。',flush=True)
            page.wait_for_event('close',timeout=0)
    elif a.cmd=='search' and a.source in ('github','zhihu-api'):api_search(con,a)
    elif a.cmd=='search' and a.source=='zhihu':
        if not a.term.strip():p.error('缺少关键词')
        def store(card):
            with con:return save(con,a.topic,'zhihu:'+a.term,card)
        with zhihu.session(folder) as page:zhihu.search(page,a,store)
    elif a.cmd in ('search','author'):
        author=a.cmd=='author'
        if not a.term.strip() or (author and not valid(a.term)):p.error('请输入关键词或有效作者 ID')
        with tab('https://www.xiaohongshu.com/user/profile/'+a.term if author else HOME) as ui:
            if author:
                a.term='author:'+a.term
                ui.wait("!!document.querySelector('section a.cover')")
            else:
                ui.search(a.term)
                ui.sort(a.sort or 'default')
            scan(con,ui,a)
    elif a.cmd=='local':local(con,a)
    elif a.cmd=='authors':
        for r in con.execute("SELECT uid,author,count(*) FROM notes WHERE uid!='' GROUP BY uid ORDER BY count(*) DESC LIMIT ?",(a.limit,)):print(*r)
    else:
        if a.cmd=='read':
            if a.source=='github':gh_fetch(con,a)
            elif a.source=='zhihu':zh_fetch(con,a,folder)
            else:fetch(con,a)
        r=con.execute("SELECT * FROM notes WHERE id=?",(a.term,)).fetchone()
        if not r:raise RuntimeError('未收录')
        if a.cmd=='mark':
            with con:con.execute("INSERT OR REPLACE INTO marks VALUES(?,?,?,?)",(a.topic,a.term,a.state,clean(a.memo)))
        else:
            print(sources.link(a.term) if a.source in ('zhihu','github') else HOME+'/'+a.term,r['title'],'缓存时间 UTC',r['fetched'] or '未读取全文')
            if not a.review_only:
                preview=con.execute('SELECT excerpt FROM previews WHERE id=?',(a.term,)).fetchone()
                if preview:print('【搜索摘要】',preview[0])
                if r['fetched']:print('【正文】',r['body'],'【已加载评论】',r['comments'],sep='\n')
            show_ocr(con,r,a.review_only)
    con.close()
def cli():
    try:
        main()
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        sys.exit(str(exc))

if __name__=='__main__':cli()
