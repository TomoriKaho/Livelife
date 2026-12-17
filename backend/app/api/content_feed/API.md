# 兴趣广场内容 API

## 文章分类与固定兴趣标签

`GET /content/articles` 新增可选 `tag`，仅接受 `/profile/interests` 的六个固定 ID，不支持自定义标签。与关键词、平台、来源组合生效；先校验分类和原文指纹、匹配标签，再分页。没有有效分类的文章只在未按标签过滤时显示；标签查询采用流式扫描，内存有界，不以最近若干条冒充全量结果，海量资料下仍需进一步索引优化。

每条新增 `source_id` 和 `processing`：state（unprocessed/pending/processing/ready/unmatched/failed/ambiguous/stale）、content_hash（标题与当前正文指纹）、version、job_id、processed_at、summary_quote、tags（tag/label/quote）、error。处理状态不阻止基础阅读；摘要为 Agent 选取的连续原文或完整标题，标签证据逐字对应当前原文，不作为活动事实。失败只公开错误类别，不公开模型请求、诊断或配置。旧结果与当前标题/正文或版本不匹配时不返回旧摘要、标签，也不能命中标签查询。重复处理、更新及有限重试复用[内部处理与分类规则](../../services/content/README.md#文章分类结果与更新)。

公开内容、分类和手动标签筛选不要求登录，也不会修改个人兴趣。个性化候选单独消费 [#8 推荐接口](../recommendations/API.md)，关闭后不使用相应画像。文章收藏使用[独立账号资源](../favorites/ARTICLES.md)，与活动收藏分开。

## GET /content/calendar

公开只读，无需登录，成功响应禁止缓存。必填 `start`、`end` 为 YYYY-MM-DD，北京时间日期窗口 `[start,end)`，跨度 1–366 天。`undated=false` 默认查日期范围；true 单独查延期未定及无日期活动，不受窗口日期过滤。可选 `platform` 精确筛选；`limit` 默认/最大100、最小1，`offset` 非负。按日期、开始时刻及 UUID 升序，默认返回 ActivityPage，next_offset 非空时继续读取，客户端按 ID 去重。分页不是数据库快照，并发更新期间可刷新重新查询。

月历和周历可传 `summary=true`。每条仅含 `attendance` 和日历所需的 `information` 字段（活动 ID、标题、平台、来源名称、起止日期与时刻、全天标志、状态、地点文字和地点对象）。页面按同一活动 ID 打开详情，读取正文、来源证据与变更历史。

不套用地图地点/开始时刻门槛；线上、地点未解析、仅日期、全天及跨日均可返回。日期范围包含结束日期，时刻区间为半开区间；起止精度可以不同，明确的结束日期或结束时刻仍参与跨日查询。只有开始时刻且完全没有结束日期/时刻时按时间点；仅日期不补零点。取消保留原日期及 cancelled，延期未定放 undated 查询。完全无时间的普通文章不当活动。无效参数422、数据库未配置503、查询失败5xx，空结果200空列表。

```bash
curl 'http://127.0.0.1:8000/content/calendar?start=2026-12-01&end=2027-01-01&limit=100'
```

ActivityDetail 的 information 增加 activity_end_date（含该日）、activity_all_day、activity_status、activity_revision、activity_changed_at；未知日期/时刻为 null。changes 为按版本倒序的变更记录，包含 before/after、evidence（平台、来源、原文链接及摘录）、announced_at、processed_at、actor、reason。事实与时间进度分开，不能将 ended 写成 cancelled；来源正文、原因和证据均作为纯文本显示，不执行 HTML。只返回公开资料，记录不可用仍返回404。历史依据保留在数据库与处理任务，不因收藏取消而消失。

## 活动列表与详情

`GET /content/activities` 和 `GET /content/activities/{identity}` 为公开只读接口，不需要登录；地图、日历、收藏使用同一活动 UUID。不提供处理或管理 HTTP 入口。来源关系与自动化边界以[拆分契约](../../services/content/README.md#单篇文章的多活动拆分与自动重处理108)为主要来源。

列表采用 `InformationQuery` 字段，完整类型见 OpenAPI：默认 limit=50、最大100，offset非负，按获取时间、UUID倒序。服务端强制 activity_objects_only=true、exclude_activities=false，不能借此读取文章列表。events_only=true 可进一步要求明确开始时刻和地图地点。关键词、平台、来源、时间和半径过滤沿用统一查询；时刻窗口仍要求明确开始时刻，只有日期/完全未知时间的活动可在不指定时刻窗口时读取，不臆测全天时段。返回 `{"items":[<ActivityDetail>],"next_offset":null}`，空结果不回退样例。

详情结构如下，仅展示关键字段，information完整字段见OpenAPI/Information Schema：

```json
{
  "information":{"id":"<活动UUID>","title":"星空讲座","content":"本活动选中的原文事实"},
  "group_id":"<同组场次UUID>",
  "attendance":"offline",
  "registration_text":"报名：无需预约",
  "sources":[{"article_id":"<文章UUID>","platform":"pku_library","source_id":"<文章来源ID>","source_url":"https://example.com/article","title":"每周活动合集","processing_job_id":"<任务UUID>","evidence":{"source_span":[0,50]}}]
}
```

content仅承载本活动选中事实，不代表完整文章；可包含显式声明适用于本场的公共说明，不能因同组而串用其他场次的事实。source_url指向实际来源。source_span为关联处理任务原文中的 Unicode 码点区间 `[start,end)`，不是 UTF-16、字节或 HTML 偏移，不能套用到更新后的正文；字段quote及任务快照一起构成证据。存在公共信息时 evidence.shared_context 保存公共字段及独立 source_span，inherit_shared_fields 表示本场声明继承的字段；normalization_notices 记录缺少年份/完整日期导致统一时间字段保留 null 等原因。活动ID不随数组顺序改变，同一场混合线上线下为一条，不同场次各有ID并可共用group_id。attendance为offline/online/hybrid/unknown，registration_text为原文文字或null，不自动访问其链接。

缺失字段保留null。尚未接管的旧单活动也可读取，group_id=null、attendance=unknown、sources=[]，不补造处理证据。详情仅公开可用活动及符合活动字段条件的旧单活动；文章、demo 平台及已下架投影/活动均返回404，不因文章携带时间/地点元数据而作为另一个活动公开。当前信息库没有逐条可见性授权字段，只能导入允许公开分发的资料，详情不返回 raw_content/raw_payload。

不存在或不可公开读取返回404，非法UUID/查询返回422，数据库未配置返回503；成功及详情404响应禁止缓存。404不区分不存在与下架，前端不据网络错误推断下架。`information.source_name` 是来源名称而非主办方，`published_at` 是来源原文发布时间、`fetched_at` 是最新获取时间、`processed_at` 是信息处理更新时间；三者不互相补造。正文与来源证据按纯文本提供，客户端只允许 HTTP(S) 外链，不执行来源脚本。移除活动排除公开列表和检索，已有收藏保留最小不可用快照。前端统一入口、错误及返回规则见[详情说明](../../../../frontend/src/pages/detail/README.md)。

对已拆分文章，`GET /content/articles`只展示原文一次、排除子活动投影，旧记录保持兼容。

## GET /content/articles

公开、只读，无需登录；直接复用已入库的信息，不需要模型、推荐或画像配置。仅允许导入可公开分发的内容，当前信息表没有逐条可见性字段，不应导入私有信息。

可选查询参数：`keyword`（1–500 字符，标题、正文、来源名称和活动地点的不区分大小写字面子串）、`platform`（小写平台标识，最多 64 字符）、`source_name`（1–500 字符，完整来源名称精确匹配），以及上文的固定兴趣 `tag`。前三项文本去除首尾空白，空条件应省略；未选标签时省略 `tag`。条件取交集；推荐参数不在此接口支持范围内，未知参数返回 422。

`limit` 默认 20，范围 1–50；`offset` 默认 0，非负。按采集时间倒序、UUID 倒序排序。`next_offset` 为下一页偏移或 null。相同采集时间仍有确定顺序；分页期间数据更新可能造成重复或遗漏，客户端按 ID 去重并可刷新。这不是数据库快照游标。

200 示例：

```json
{"items":[{"id":"d071799c-922e-4b8c-b549-778918d60120","source_id":"example-article","title":null,"excerpt":"公开内容正文摘录","platform":"wechat","source_name":null,"source_url":null,"published_at":null,"fetched_at":"2026-11-18T04:00:00Z","processing":{"state":"unprocessed","content_hash":"9753eaa8eabaf8c969c7ed3bd368c8aceac280849a0472277444b57990ed9ec6","version":"campus-interests-v1","job_id":null,"processed_at":null,"summary_quote":null,"tags":[],"error":null}}],"next_offset":null}
```

完整类型见 OpenAPI。`id` 为更新保持不变的信息 UUID；`excerpt` 为合并空白后的纯文本正文前 300 字符，截断时追加省略号，不是 AI 摘要。现有采集适配器输出纯文本；摘录层不再解析 HTML 或解码实体，以保留比较表达式、泛型和标签示例等原文。客户端必须按文本显示，不能作为 HTML 注入。空白正文的摘录为空字符串；不返回原始载荷或完整正文。时间为带时区时间。标题、来源名称、链接和发布时间可为 null，不编造缺失值。

客户端分别显示“未提供标题”“来源名称缺失”“暂无正文摘录”“暂无原文链接”和“发布时间未知”。只有 HTTP(S) 原文链接可打开，按纯文本显示所有来源内容，不执行 HTML。响应为 `Cache-Control: no-store`。

参数无效返回 422；数据库未配置返回 503，沿用 `{"detail":"Database is not configured"}`；数据库运行故障为服务端错误，客户端提示重试。空库和无匹配返回 200 空列表，不回退样例。列表不调用模型，分类和文章收藏需升级至 `0016_article_feed`，相关资源边界见上文。
