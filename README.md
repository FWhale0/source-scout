# SourceScout

在本地检索、阅读和整理小红书、知乎与 GitHub 的公开内容。主命令为 `scout`，保留 `xhs` 兼容已有脚本。

小红书浏览器模式通过已授权的专用 Chromium 会话在临时标签中读取网页，结束后关闭该标签。项目不托管登录，遇到验证或访问限制请停止，回到专用浏览器手动处理。

## 安装

使用 Python 3.12 和支持 FTS5 trigram 的 SQLite。Windows PowerShell 示例

    python -m venv .venv
    .venv/Scripts/python.exe -m pip install -e ".[ocr]"
    .venv/Scripts/python.exe -m unittest -v
    $env:PYTHONUTF8='1'
    $x = (Resolve-Path .venv/Scripts/scout.exe).Path

默认沿用用户目录 .codex/skills/xiaohongshu-search/local.json 的 port_file。也可设置 XHS_CDP_PORT_FILE 或 XHS_CDP_PORT 指向已授权的本机专用浏览器。不要向网络开放调试接口。离线命令无需浏览器。

## 排序与跟读

    & $x search "盈利稳定性" --sort latest --new-only --limit 20 --topic quant
    & $x search "盈利稳定性" --sort comments --new-only --limit 20 --topic quant
    & $x read 笔记ID --comments 30 --replies 3 --topic quant

--sort 支持 default（默认综合）、latest（最新）、likes（最多点赞）、comments（最多评论）、saves（最多收藏），只用于 search 或 read 时的关键词搜索。非默认排序会核对页面选中项和首批卡片变化，无法确认时停止。索引会记录每条笔记最近一次命中的搜索词、排序和滚动深度，read 重新访问时沿用，仍可能因排名变化找不到。可用 --query 和 --sort 手动指定。

## 研究流程

    & $x search "盈利稳定性" --topic quant --limit 40 --scroll 6 --new-only
    & $x local "盈利" --topic quant --topic-only --unread
    & $x read 笔记ID --query "盈利稳定性" --topic quant --comments 12 --ocr 3
    & $x show 笔记ID
    & $x mark 笔记ID --topic quant --state 跟进 --memo "待核对样本区间"
    & $x authors
    & $x author 作者ID --topic quant --new-only
    & $x local "盈利" --author 作者ID

- search 和 author 输出笔记 ID、标题、作者、作者 ID。--limit 限制输出数量，--new-only 按新增记录计数，跳过旧笔记后继续查找。默认滚动最多 4 次，新增模式最多 10 次。可用 --scroll 设置 0 到 20 次。单次最多检查 200 条不同笔记，页面到底且连续三轮无新增卡片时提前停止。作者追踪通过重复执行 author 完成，没有订阅或后台任务。
- read 默认重用已有缓存。需要更新评论或全文时加 --refresh 并指定所需评论数和图片页数。搜索排名变化时可用 --query 指定另一个能找到此条目的搜索词。show 只读本地。普通读取不等于用户已审阅。
- 评论按页面顺序编号，回复标明所属主楼和可见作者标签，不推断具体回复对象。--replies 0 到 5 指定尝试展开折叠回复的次数，默认 0，正数会重新访问页面。--comments 限制主楼和回复合计条数，最多 60 条。网页未加载的内容不会收录。图片 OCR 仅识别可见轮播截图，最多 30 页，视频和小字可能漏读，数值需核对原图。截图只在内存中处理。
- local 检索标题、作者、正文、评论和 OCR。至少 3 个字符使用 FTS5，短词扫描。默认跨主题查找，--topic-only 限本主题。未标记等同于 --unread。mark 支持读过、跟进、已验证、跳过，每个主题独立。
- 默认存储在本项目 data/notes.sqlite，可用 XHS_DATA 指定私有目录。数据库未加密，缓存文字、作者和历史查询仅留本地。不要提交或分享数据、账户资料和访问参数。仅在授权范围内按需读取，避免密集访问。
- 全局 xiaohongshu-search 技能是本机独立配置。换电脑后需重新指定安装路径和专用浏览器会话。

## 维护

browser.py 负责页面操作，research.py 管理 CLI、SQLite、OCR。页面改版时先检查可见元素，严禁通过绕过验证继续获取内容。离线单元测试不发起网络访问。

## OCR 复核

    & $x read 笔记ID --ocr 5 --review-only
    & $x show 笔记ID --review-only

默认保留原文，显示每页行置信度算术平均值，标出低于 0.85 的行。短页（少于 40 字）提示检查漏识别。百分比、小数、部分带单位数字和公式符号独立提示，不受分数影响。阈值为初筛经验值，分数不是识别正确率。图表、缺失的负号或未识别的行可能无法发现。

--review-only 仅列出待核对内容，未评分或文字少且无命中时显示前两行。旧缓存没有分数，可用 read 笔记ID --refresh --ocr 5 补采，页数按原笔记设置。分数与文字分开存放，全文索引不包含提示。原始截图不落盘。

## 知乎浏览器入口（实验版）

安装 Edge，在项目虚拟环境运行以下命令。登录可直接双击 zhihu-login.cmd，手动完成后关闭浏览器窗口。使用单独的 data/zhihu-profile，仅保存在本机，勿上传或复制浏览器资料。正在登录时不要同时发起搜索。

    .venv/Scripts/python.exe -m pip install -e ".[zhihu,ocr]"
    $x = (Resolve-Path .venv/Scripts/scout.exe).Path
    & $x login --source zhihu
    & $x search "ROE 稳定性" --source zhihu --topic quant --limit 15 --scroll 4
    & $x read zh:q:问题数字ID:a:回答数字ID --topic quant --comments 10 --ocr 2
    & $x read https://zhuanlan.zhihu.com/p/2069112363299746742 --topic quant
    & $x local "稳定性" --source zhihu
    & $x show zh:p:2069112363299746742
    & $x mark zh:p:2069112363299746742 --topic quant --state 跟进
    & $x read https://zhuanlan.zhihu.com/p/2069112363299746742 --html .\article.html

search 默认仍搜小红书，local 默认跨来源。知乎搜索使用网页默认顺序，仅收录带单条回答或专栏链接的卡片，不将问题页当作回答。read 可用规范链接或带 zh: 前缀的 ID。评论仅尝试展开已显示的评论入口，未加载时不代表没有评论。OCR 只对正文中能正常显示的图片截图。站内排序、作者动态和二级评论展开暂未实现。网页限制、折叠或登录失效时请检查可见页面，不保证全文完整。访问过的正文默认走缓存，--refresh 可更新。

离线输入仅支持本机保存的 UTF-8 HTML，必须有匹配的 canonical 链接和已渲染的正文结构。离线模式禁用页面脚本并拦截外部请求，不读取外链图片。仅导入可信公开页面。该功能无需知乎开发者密钥，不调用付费接口。

## GitHub 与知乎官方搜索

在项目虚拟环境中运行。升级已有安装后执行 `python -m pip install --no-deps -e .`。

```powershell
scout search "ROE 稳定性 因子 in:readme" --source github --topic source_eval --limit 10 --preview 100
scout read gh:wifaquant/hs300
scout search "repo:microsoft/qlib factor" --source github --issues --limit 5
scout read gh:microsoft/qlib/issues/2379 --comments 5
scout local "_group_return" --source github
scout search "ROE 稳定性 因子" --source zhihu-api --ask-secret --topic source_eval --limit 10 --preview 100
scout show zh:p:595717883
```

GitHub 使用匿名公开接口，受 IP 额度限制。仓库可按 --sort stars 排序，Issues 可按 --sort comments 排序。仓库 read 保存 README，Issue read 保存正文及指定数量的首批评论。更新缓存用 --refresh。搜索 in:readme 只定位仓库，需 read 后才能本地检索全文。未下载或执行仓库代码。

知乎可通过环境变量 ZHIHU_ACCESS_SECRET 或交互输入密钥。调用前查询免费余额，未知或不足两次时停止，余额可能有延迟。一次搜索最多 10 条，--new-only 仅在本次响应内去重。摘要与正文分开保存，show 查看本地内容，read 仍使用浏览器读取单篇文章或回答。local 可跨来源检索，知乎两种入口共享同一批本地记录。
