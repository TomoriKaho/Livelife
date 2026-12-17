# 通用信息系统

公开内容的兴趣分类复用本模块内部 Agent 的任务引擎、模型传输、预算、重试与审计；仅传标题和正文，逐字证据校验后自动发布分类，不生成或覆盖结构化活动事实。实现与独立 worker 操作见[个性化推荐](../../../README.md#个性化推荐与本地提醒)，共用边界见[架构说明](../../../../docs/architecture.md#个性化与通知边界)。公开推荐请求不触发模型调用，失败回退通用候选。

为活动列表、日历、地图、推荐和 Agent 等后端模块提供共同的信息来源。[#60](https://github.com/TomoriKaho/Livelife/issues/60) 的 Python 服务负责采集契约、SQL 持久化和统一查询。[#63](https://github.com/TomoriKaho/Livelife/issues/63) 本地 Demo 用独立 HTTP 入口验证公众号原文导入、[#61](https://github.com/TomoriKaho/Livelife/issues/61) 所需的附近活动筛选，以及 Agent 可读取的检索文本。

信息变更通过迁移 `0009_hybrid_retrieval` 的数据库触发器同步索引版本，涵盖新增、更新和删除；任务状态与信息写入同事务，原有快照幂等规则不变。采集入库不调用模型，独立 worker 负责分块和编码；索引未就绪或服务失败时仍可关键词查询。配置、迁移前提、失败重试和重建统一见[检索模块](../retrieval/README.md)。

兴趣广场的标准公开 HTTP 适配为 [`GET /content/articles`](../../api/content_feed/API.md)，`feed.py` 复用统一查询并生成纯文本正文摘录，不需要模型配置。内部 `InformationQuery.source_name` 支持完整来源名称精确匹配，可与平台及关键词组合，不改变其他查询默认行为。

## 文章分类结果与更新

兴趣广场复用 `ContentClassification` 中的固定兴趣 ID 与原文摘录；`content_processing_links` 关联文章 UUID、当前标题/正文指纹和已有内部 Agent 任务，用于公开等待、运行、失败和过期状态。任务与尝试日志继续由 #101 维护，不另建模型通道。`recommendations.worker` 同时处理当前公开原文（包括14天推荐窗口之外的旧文，以及带取消/延期活动元数据的原文）与有效活动；活动推荐仍排除取消、延期或不可用活动，不在读取请求中联网生成。

分类幂等键沿用来源、内容哈希、模型身份和版本；相同输入复用任务。标题/正文更新后旧摘要和标签立即停止对外生效，下次 worker 重新处理，验证当前指纹后才发布。仅来源/采集元数据更新且正文不变时可复用结果。空标签明确为 unmatched；缺少逐字依据为 ambiguous；未配置模型、服务不可用及额度错误为 failed，基础原文照常读取。暂时性错误及显式 `--retry-failed` 的冷却、额度、尝试上限沿用[后端 worker 配置](../../../README.md#个性化推荐与本地提醒)。没有成功结果时不制造摘要或匹配标签。

不向模型发送账号偏好、收藏或位置。用户自定义标签本期不开放，六个目录 ID 由[个人资料契约](../../api/profile/API.md#get-profileinterests)维护；公开标签筛选与账号推荐是独立行为。文章收藏不复制正文或生成结果，原文不可用后的最小快照与注销清理见[文章收藏契约](../../api/favorites/ARTICLES.md)。

## 地点目录导入与旧数据回填

标准地图接口见[地图活动查询 API](../../api/locations/API.md)。`content.map_query` 负责时间、关键词、半径与建筑排序；`InformationAggregator` 在写入时调用 `LocationResolver`。前端只展示结构化地点，不重复匹配原文。`InformationQuery.order_by` 默认仍为采集时间倒序，地图显式选择 `activity`，按开始时间和 UUID 升序。

在已设置开发用 `DATABASE_URL` 的 backend 终端执行：

```bash
uv run --locked alembic upgrade head
uv run --locked python -m app.services.content.catalog
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

导入工具只添加缺失地点和别名，不覆盖已维护坐标；随后重新解析尚无 `place_id` 的旧记录，保留来源与采集时间。重复运行不会重复插入；歧义保留候选，不自动选一个地点。正式数据库操作仍需负责人授权，API 启动和 GET 查询均不会自动运行该工具。空目录返回空地图结果，不能靠前端匹配绕过目录初始化。

`places.json` 的具名建筑来自仓库 [campus.json](../../../../frontend/src/assets/maps/campus.json)，坐标是建筑轮廓顶点均值经原投影逆变换的 WGS84 建筑级参考点，不是门口或室内测绘。已有八个地点的稳定 ID 保留，其他地点采用带 OSM 建筑 ID 的目录 ID；后续地图替换需维护 `building_id` 映射。来源与 ODbL 许可见[地图许可](../../../../frontend/src/assets/maps/LICENSE.md)，公开分发须保留署名与许可。地点目录不包含活动或个人位置；Demo 和标准服务共用这份目录。

### 补充场地与校外地点

以下 WGS84 坐标为轮廓去掉闭合重复末点后的顶点均值，不是入口或室内测绘。`building_id=null`，不伪造校园建筑关联；解析精度为 `site`。地图客户端是否显示校外范围是另一项能力，目录入库不代表校园底图已扩展。

| 地点 / 稳定 ID | 经度 / 纬度 | 核实与别名 |
| --- | --- | --- |
| 二体网球场 / `pku:yanyuan:tennis-2` | 116.301119875 / 39.98943555 | [OSM way 226702940](https://www.openstreetmap.org/way/226702940)，仓库 `yanyuan-osm.json` 保存同一网球场轮廓；[北大体育教研部场馆介绍](https://pe.pku.edu.cn/zhcg/cgjs.htm)说明二体有室外网球场。别名仅“第二体育馆网球场”“北京大学二体网球场”，不是第二体育馆或二体篮球场。 |
| 北京大学红楼 / `pku:offcampus:red-building` | 116.39914353846153 / 39.92331917692308 | [OSM way 187204004 v8](https://www.openstreetmap.org/way/187204004/history)，[北京市官方介绍](https://www.beijing.gov.cn/renwen/rwzyd/qgzdwwbhdw/bjdxhl/202210/t20221024_2842307.html)核实东城区五四大街29号；别名仅“北大红楼”，校区标记为“北京东城（校外）”。 |

OSM 红楼对象附带的门牌标签与官方地址不一致，门牌以官方29号为准，坐标取其明确命名的建筑轮廓；不把该标签作为地址别名。原始 OSM 数据沿用 ODbL 署名要求。地点目录不增加“红楼”“网球场”“二体”等泛称。新增两地点拒绝以其名称开头的更长场所名称；红楼文本显式出现矛盾区名或五四大街其他门牌号时不匹配。更多自然语言地址歧义仍需人工核对，不是通用地址解析器。

## 三个官网信源接入标准后端

[`official_events.py`](../ingestion/official_events.py) 是显式运行的采集命令：直接请求图书馆、百周年纪念讲堂、数学科学学院官网，按各站页面字段提取标题、活动时间和地点，再通过 `InformationAggregator` 写入同一信息表。地图和日历都读取标准 `GET /locations/activities`，不依赖 `content_demo`，不在请求或服务启动时联网采集。

先按[后端开发入口](../../../README.md#本地数据库自动准备)启动持久本地 PostgreSQL。以下命令在 backend 执行；写库前将开发入口打印的本地连接串设置为当前终端的 `DATABASE_URL`：

```bash
# 仅采集，先核对 records.json 和 failures.json
uv run --locked python -m app.services.ingestion.official_events
# 明确导入同一批经过核对的记录；可重复执行，不增加重复活动
uv run --locked python -m app.services.ingestion.official_events \
  --import-records .local/official-events/records.json --write
```

[`official_events.json`](../ingestion/official_events.json) 保存人工选定的 11 个原文链接，来自三个直接信源，活动日期为 2026-11-07 至 2026-11-18。这是可重复采集的首批 URL 清单，不是账号历史发现或持续自动更新服务。可通过 `--manifest` 传入同格式清单，每批最多 20 篇；每页最多重试三次，有超时、失败报告和请求间隔。失败时保留本地快照并停止本批入库，不用示例填补。别名无法唯一匹配时停止导入，需核对地点；不能由模型猜坐标。

原始 HTML 按 SHA-256 保存到被忽略的 `.local/official-events/`，结构化记录保留 URL、采集时间、解析器版本、时间/地点证据和 HTML 摘要。可重放相同记录；数据库保留稳定 UUID，原始快照留在开发磁盘。`pku-official-v2` 兼容图书馆“地 点”字段，并在事实摘录后保留官网文章容器内的纯文本，包括主讲人、摘要及参与说明；导航、页脚、脚本和样式不进入正文。`raw_payload.text_scope` 区分已提取文章容器与仅有事实摘录的旧布局，此文本采集入口不识别图片和二维码；获准海报需显式走[海报识别流程](posters/README.md)，不能把文本采集当作完整图片读取。完整网页不直接渲染到前端。当前每篇选定文章只有一个活动，来源 ID 为 `文章标识:event:1`；该规则采集模式不拆分合集；多活动可显式采用下文的 Agent 自动拆分流程。取消活动识别、通用历史版本库和增量调度仍待后续任务。

活动时间按北京时间解析，发布时刻不从不可靠的 CMS 元数据猜测，缺失结束时间保留 null。已结束活动仍可按历史窗口查看；地图默认只显示今天至后天尚未结束的活动。地点关联沿用统一目录，新增的“智华楼”“四元厅”别名依据[数学学院原文](https://math.pku.edu.cn/kxyj/xsbg/tlb/dynamicsystems/26997626f8f14730bae48d04c3630ac4.htm)中“智华楼四元厅-224,225室”的明确对应关系，保持建筑级精度。

## 运行本地 Demo

在 `backend` 目录执行以下命令，打开 [交互式接口](http://127.0.0.1:18763/docs)。进程监听本机，允许 `http://127.0.0.1:8775` 与 `http://localhost:8775` 的 GET/POST 联调请求，并使用退出时清理的 SQLite 数据库，默认导入[北大图书馆讲座](https://lib.pku.edu.cn/hdrl/0a32a64919294d338dd72b58de36d348.htm)和[百周年纪念讲堂公告](https://hall.pku.edu.cn/hdgp/zxyc/l/e1020fa7bc6f463facebacabd50c5340.htm)的两条活动样本，以及三条标为 `platform=demo` 的合成地点解析样本。

```bash
uv run --locked python -m app.content_demo
```

| 本地接口 | 用途 |
| --- | --- |
| `GET /places` | 地点 ID、名称、校区、地图建筑 ID 和 WGS84 经纬度 |
| `GET /places/resolve?text=理教106` | 地点原文解析结果与匹配地点的坐标 |
| `GET /places/{place_id}/aliases` | 查看地点别名，地点不存在时返回 `404` |
| `POST /information` | 导入单条信息并自动解析 `activity_location`，未知的显式地点 ID 返回 `422` |
| `POST /events/nearby` | 直接接收 #82 的设备位置对象及半径，返回筛选后的活动 |
| `GET /information` | 统一查询所有条目，支持组合筛选 |
| `GET /events` | 同样的筛选参数，结果须有开始时刻和已关联地图地点 |
| `GET /information/{id}/chunks` | 供 Agent 读取的条目、来源及分块。条目不存在时返回 `404` |

地图调用时只需传查询中心经纬度和半径。以下请求查询纪念讲堂附近 120 米内的活动。字段校验失败时返回 `422`。

```bash
curl 'http://127.0.0.1:18763/events?longitude=116.30452&latitude=39.98857&radius_m=120'
```

### 统一地点库与文本解析

`information_places` 维护独立的地点 ID、名称、校区、WGS84 经纬度，以及可选的地图 `building_id`。`information_place_aliases` 保存地点别名，同一个别名可以对应多个地点。目录包含地图中的 161 个具名建筑及经核实补充的场地/校外地点，其中图书馆、纪念讲堂、理教、一至四教和古籍图书馆保留人工补充的别名。地点坐标取自[校园地图](../../../../frontend/src/assets/maps/campus.json)建筑轮廓的顶点均值，授权见[地图数据说明](../../../../frontend/src/assets/maps/LICENSE.md)。

采集器先把有来源依据的地点文字写入 `activity_location`。汇总服务在同一入库事务中执行 [`LocationResolver`](locations.py)，兼容全角字符、空白及英文字母大小写，通过名称和别名定位建筑，再提取紧随其后的教室号和显式楼层。匹配优先采用完整名称，多个地点候选保留歧义。调用方显式指定已登记的 `place_id` 时以该关联为准，解析方法标为 `explicit`。

| 输入 | 结果 |
| --- | --- |
| `理教 １０６` | `pku:yanyuan:science-teaching`，教室 `106`，对应地图建筑 `444991872` |
| `理科教学楼二层B106教室` | 理科教学楼，教室 `B106`，原文楼层 `二层` |
| `图书馆培训教室208+在线` | 图书馆，教室 `208`，原文保留线上部分 |
| `教学楼106` | `ambiguous`，返回多个地点 ID 候选，坐标为空 |
| `报告厅` 或 `清华图书馆` | `unmatched`，坐标为空 |

结果保存在 `Information.location_resolution`，包含 `status`、`place_id`、`room`、`floor`、`precision`、`method`、`matched_alias`、`evidence`、`candidates` 和解析器版本。有校园建筑轮廓关联时精度为 `building`，无建筑关联的参考地点为 `site`，楼层只从原文明示信息提取。多房间列表保留在原文，单值 `room` 留空。未知或歧义地点的条目可通过通用查询读取，附近活动查询要求已有地图关联。更新原文后重新解析，地点消失时清除此前的关联，旧快照重放遵循原有时间戳规则。

地点库当前覆盖上述燕园建筑，解析规则处理已提取的地点字段。任意文章的自动地点抽取、跨校区消歧、室内坐标和别名维护界面待后续接入。

地图室内展示沿用 `place.building_id` 与 `location_resolution.room/floor`，未新增 HTTP 字段或数据库迁移。前端依据[室内资料目录](../../../../frontend/src/pages/map/MODELING.md#分级室内资料)的稳定建筑/楼层/教室标识做展示关联：已登记教室可以明确对应楼层；未登记房间不根据首位数字推层，显式楼层与登记教室冲突时不落图，原始地点文字仍保留。历史图的相对坐标不回写 `information_places`，建筑 WGS84 坐标及 `precision=building/site` 保持原语义，不提升为室内定位精度。当前无真实课程/空闲教室数据，活动列表为空不表示教室空闲。

图书馆总馆室内目录增加L1—L4的公开空间，区别东区D201与西区201，并保留空间用途。`campus-alias-v4` 在提取房号时保留“东区/西区/北配楼/南配楼”，也保留原文明示的报告厅、阅览室等空间名称；这只补充 `room` 文字，不推定楼层、存在性或坐标。多房间/空间列表不强取第一项，未知名称由客户端继续保留建筑级。字段示例见[地图API](../../api/locations/API.md)，布局与别名的主要来源见上述室内目录。新采集/重处理使用新规则，已保存的解析结果不会因查询自动变化，需按原有处理流程重新解析；本次无数据库迁移或自动历史重写。

### 对齐 #82 的设备位置接口

[`DeviceLocation`](../../schemas/location.py) 对齐 [#82 的 `CurrentLocation`](https://github.com/TomoriKaho/Livelife/blob/f397902b9ccfcc1ae087c363172c04de422714c5/frontend/src/platform/location.ts)。坐标为 WGS-84，沿用 `latitude`、`longitude`、米制 `accuracy`、Unix 毫秒 `timestamp` 和可选 `heading`。设备位置仅用于本次查询，存储的是活动所关联的地点。

`POST /events/nearby` 接收 `{location, radius_m, filters}`。`filters` 支持统一查询的关键词、来源、时间窗和分页，坐标及半径只在外层提供。Demo 接受两分钟内的位置并容许最多十秒的未来时钟偏差，过期或非法参数返回 `422`。`accuracy` 用于描述设备误差，搜索范围始终由 `radius_m` 决定。#82 临时定位失败后可能保留旧位置，因此调用方应在过期时刷新。

以下片段在前端确认 #82 的 `locationTrackingState.value` 为 `located` 且已获得 `currentLocation.value` 后使用，实际接口地址按同源代理或联调配置提供。

```javascript
const response = await fetch('/events/nearby', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    location: currentLocation.value,
    radius_m: 300,
    filters: { keyword: '讲座', limit: 20 },
  }),
});
```

这一步会将查询中心发送给信息系统，地图调用方按位置变化节流，取消旧请求，并丢弃迟到响应。地图绘制继续使用自身米制投影，活动结果通过 `place.building_id` 找到建筑。地图页面的本地接入与浏览器验证见[地图说明](../../../../frontend/src/pages/map/README.md#本地信息系统联调)，物理设备定位仍须真机验收。

### 自采公众号原文

`ingestion/wechat.py` 是离线原文适配器，不提供账号历史接口、登录代理、定时抓取或模型配置。
公众号名称清单仅用于确定覆盖目标；原文入口应来自微信自己的公开页面、可核实的官方分享或获准导入材料。
不要用聚合站的列表、接口、摘要或正文扩展来源；遇到验证、权限门槛或正文缺失停止该途径，记录原因。
官网公告单列来源，不能冒充同名公众号原文；旧样本与本轮近期新增也应分别统计。

用正常可见浏览器打开 `https://mp.weixin.qq.com/s/<article-id>` 或含 `__biz/mid/idx` 的 `/s` 长链接，确认标题、账号和正文可见。
在已打开原文的 Playwright CLI 会话中运行 `wechat_capture.js`。脚本仅读取公开文章元数据和纯文本，不读取 cookie、登录令牌或私人历史。
图片另按[海报识别流程](posters/README.md)显式导入，不能把文字导出当作 OCR。

```bash
# backend 目录；源材料与结果均在仓库外。按本机 CLI 会话加 -s=<会话名>。
umask 077
playwright-cli run-code --filename app/services/ingestion/wechat_capture.js > /tmp/wechat-capture.log
# 当前 CLI 输出含说明文字，不能把整个日志当 JSON 输入。
python3 - <<'PYCODE'
import json
from pathlib import Path
text = Path('/tmp/wechat-capture.log').read_text()
result, _ = json.JSONDecoder().raw_decode(text.split('### Result\n', 1)[1].lstrip())
Path('/tmp/wechat-article.json').write_text(json.dumps(result, ensure_ascii=False))
PYCODE
uv run --locked python -m app.services.ingestion.wechat /tmp/wechat-article.json \
  --output /tmp/wechat-normalized.json
```

准备入口接受一个 `InformationInput` 对象或最多100篇数组，文件限10MB；整批校验平台、标题、账号、非空正文、URL与身份，拒绝批内重复身份。
`source_id` 可省略，由原文链接确定；显式提供但不一致时拒绝。长链接使用历史兼容的 `biz:mid:idx`，`sn` 和跟踪参数不参与身份；同一 `mid` 的不同 `idx` 不合并。
短链接页面若公开提供 `biz/mid/idx`，采集脚本据此输出长链接身份；与已有长链接不一致时停止。
没有这些元数据的短链接保留旧短链 ID，**不能只凭标题合并短长链接**。旧库中已使用短链 ID 的条目需先核对身份，再走已有修订流程，不直接重复导入为长链记录，以免影响收藏引用。
URL移除跟踪、会话参数和片段，保留原文身份及可用 `sn`。`published_at` 未可靠解析时为空，不用抓取时间补发布时间。

准备命令不会连接数据库或发布活动，并拒绝携带预填活动时间、地点、坐标关联等推断字段的原文输入；输出文件不能覆盖输入文件。
实际处理使用项目标准路径，先按[后端说明](../../../README.md#本地数据库自动准备)启动独立开发库、完成迁移并显式导入地点目录，然后：

```bash
# DATABASE_URL 只指向已迁移的独立开发库；不要复用共享环境配置。
uv run --locked python -m app.services.content.catalog
uv run --locked python -m app.services.content.splitting submit /tmp/wechat-normalized.json
uv run --locked python -m app.services.content.splitting run <job-uuid>
```

自动拆分需要服务端模型配置，未配置时明确失败，不能宣称完成模型处理。
无模型时可用下文[#101人工回退](#内部-agent-信息处理101)核对明确的单活动，保留处理人、原文摘录和缺失字段；多活动、取消改期不塞进单活动入口。
文章数量不等于活动数量；日历核对 `/content/calendar` 的 `information.id`，地图核对 `/locations/activities` 的同一 `id`。
只有原文明示时刻且地点库唯一匹配、实际能查回的记录才计地图覆盖；无年份、未识别海报、地点歧义、多场次尚未处理均单列待补。
重复导入应核对 UUID 和记录数，不只检查 HTTP 成功。地图半径查询还须提供新鲜 `timestamp`，见[地图接口](../../api/locations/API.md)。

专项回归：`uv run --locked pytest tests/test_wechat.py tests/test_information.py tests/test_official_events.py`。
浏览器脚本的合成 DOM 回归需要 Node.js；实际微信访问、真实数据库、模型和前端联调须在 PR 中分别记录，不把替身测试算作采集成功。

### 课程与教室信源

登录北大门户后，院系课表 `retrCourseScheduleList.do` 返回课程号、班号、周次和含教室的上课时间，数学科学学院样本同时验证了本科、研究生课表。同一请求匿名访问返回 `401`。本人课表也含节次、周次和地点。空闲教室 `retrClassRoomFree.do` 无需登录即可取得房间、容量和分节次状态。选课系统的选课计划和结果页本次显示系统提示，未取得选课快照。[北大门户](https://portal.pku.edu.cn/) · [选课系统](https://elective.pku.edu.cn/)

后续课程适配建议保留学年学期、课程号、班号、周次、星期、节次和教室原文，按校历和作息表展开到具体日期，再关联统一地点 ID。个人课表留在用户授权范围内，公共课表才作为共享信源。选课快照无法从官方渠道取得时，可单独评估拼好课。

## 内部 Agent 信息处理（#101）

`app.services.content.processing` 接收已获取的 `InformationInput` 原文，不负责联网采集或定时调度。它复用服务端模型配置与 HTTP 传输工具，但使用独立提取提示词、任务表及额度记录，不创建用户聊天、读取私人历史或扣用户聊天额度。`processing/schemas.py` 是内部候选契约的主要来源；不新增 HTTP API。

```text
本地原文 JSON → submit（持久化原文与内容哈希）
             → run（模型提取 → 类型/原文证据校验 → 地点目录解析）
             → needs_review（保留候选，不进入公开查询）
             → 人工核对 → publish（仅新增）→ information_items → 现有查询服务
```

首版只提取单活动的日期、起止时刻、报名截止、地点文字以及候选摘要。每个非空活动字段必须附连续原文摘录；日期必须有显式年月日（支持空格和全角排版），时刻需原文明示 H:MM 或 HH:MM，按北京时间处理，不从发布日期猜年份。原文缺年份、只有相对日期或其他未支持表达时留空。地点 ID 和坐标不由模型生成，沿用地点目录解析。证据存在不代表语义正确，摘要和字段仍必须人工核对；多活动、取消/改期、冲突或不确定内容仅保留候选，后续分别由 #108/#109/#110 处理。

处理版本 `campus-extraction-v5` 将模型选择与程序格式化分开：模型的地点字段只返回连续原文 `quote`，不生成地点值、ID或坐标；时间的 `value` 仅复制原文单个 H:MM 或 HH:MM，`quote` 包含该时刻及唯一完整年月日；程序转换为带时区的 ISO 时间。日期缺年份、多个日期或未支持的时刻表达不能自动转换。原始选择与转换后的候选均保留，改写、拼接和编造的证据会因原文不包含该连续片段而失败。

地点值由原文选择生成，折叠连续空白为单个空格，去除括号内侧/前面的排版空白和门牌号周围的特定横向空白；原始 quote 不变。不是删除所有空白或重写地点。摘要引用可为正文精确片段或完整原文标题，活动证据仍只接受正文。原文来源校验不能证明所选地点在语义上属于本次活动，仍需审核。

清理后的地点沿用本模块地点目录解析：唯一名称/别名命中得到 `place_id`，地图建筑 ID 和坐标来自目录，精度按目录返回 building 或 site（场地/校外地点）；多地点返回 ambiguous，目录未覆盖返回 unmatched。测试库需显式导入目录才能验证匹配。大厅、房间和球场不因名称相近而自动新增坐标，也不把外校/校外地址映射为北大建筑。

### 配置和运行

在独立开发库设置 `DATABASE_URL` 并执行 `uv run --locked alembic upgrade head`。需要地图地点匹配时按本文件前文导入地点目录。模型沿用 `AGENT_LLM_BASE_URL`、`AGENT_LLM_API_KEY`、`AGENT_LLM_MODEL`、`AGENT_LLM_REASONING_EFFORT` 和 `AGENT_LLM_TIMEOUT_SECONDS`；密钥只在服务端环境或被忽略的 backend/.env。端点须支持非流式 `/chat/completions` 和 `response_format=json_object`，不支持时明确失败，不静默换模型。

以下命令在 backend 执行。`articles.json` 是一个 `InformationInput` 对象或最多 100 条的数组，包含标题、正文、平台、稳定来源 ID、原文链接、发布方、获取时间及可用的发布时间。仅提交允许处理的公开原文或合成样本。文件不能包含凭据或私人数据；真实冷启动文章保存在仓库外，不作为测试 fixture 提交。图片内容通过[海报识别流程](posters/README.md)处理；尚未识别时需核验，纯图片文章不要在此文本入口用空正文冒充已完整提取。

```bash
uv run --locked python -m app.services.content.processing submit /absolute/path/articles.json
uv run --locked python -m app.services.content.processing run <job-uuid>
uv run --locked python -m app.services.content.processing show <job-uuid>
# 筛选失败任务，show 同时显示原文选择、失败阶段及每次尝试的诊断
uv run --locked python -m app.services.content.processing list --status failed --limit 50 --offset 0
# 仅失败后显式重试，不会自动循环调用模型；原 run --retry 仍兼容
uv run --locked python -m app.services.content.processing retry <job-uuid>
# 有界批处理：先提交并保存清单，再逐篇运行并持久保存检查点
uv run --locked python -m app.services.content.processing submit /absolute/path/articles.json > /absolute/path/jobs.json
uv run --locked python -m app.services.content.processing batch /absolute/path/jobs.json \
  --output /absolute/path/results.json
# 检查失败原因后明确执行；只重试清单内失败项，成功项复用
uv run --locked python -m app.services.content.processing batch /absolute/path/jobs.json \
  --retry-failed --output /absolute/path/retry-results.json
# 逐项核对原文、证据和候选后，由可信维护者明确执行
uv run --locked python -m app.services.content.processing publish <job-uuid> \
  --reviewed-by '<维护者标识>' --reason '<核对依据>'
```

`list` 支持状态、版本过滤及分页（单页最多 100 条）。`show` 的 `diagnosis` 提供错误分类、建议动作、剩余尝试数与当前模型/版本是否一致；切换模型或规则后，应重新 submit 原文，不能直接重试旧版本任务。`batch` 接受 submit 的 JSON 清单，去重后限 1–100 个任务，先验证所有 ID，再按请求速率串行执行。默认仅执行 pending，`--retry-failed` 仅执行 failed；不会在本轮自动重试新失败。单篇失败继续下一篇，成功项复用，预算/尝试上限仍生效；未全部达到 needs_review/published 或存在执行阻塞时返回非零退出码。每篇结束原子替换输出文件（含原文，请放在仓库外）。进程崩溃时以数据库为准，show 可查最后状态；遗留 running 需等待租约过期后显式 run 恢复，batch 不隐式接管。

命令仅供具有数据库访问权限的维护者使用，`reviewed-by` 是操作记录，不是认证机制。发布是显式新增，业务唯一约束阻止覆盖已存在来源；同一任务重复发布返回相同信息 ID。既有业务记录的修正、替换及完整审核界面交由 #110；本节人工回退只生成未发布原文的新候选；没有确认的候选不会进入地图、日历或 Agent 公开检索。原始正文保留，生成摘要不替换原文。

### 普通缺失、阻断与最小人工回退

v5 将两类问题分开：`missing_fields` 由程序按空字段计算，模型的 `notices` 解释普通缺失（未给报名截止、未写年份、时间表达暂不支持等）；`ambiguities` 仅保留事实冲突、多种解释无法选定、取消改期等阻断问题。普通缺失允许空值，不阻断维护者明确确认。多活动、不确定类型、非空 ambiguities 或地点解析 ambiguous 仍阻断发布。地点解析版本 `campus-alias-v3` 将“或/或者/与”等连接词视为分隔，多个已知地点不能只取第一个。地点 unmatched 保留文字和空 place_id，不自动猜坐标；未匹配本身不等于事实冲突。

`show.review_gate` 使用当前校验与地点目录计算 `eligible_for_confirmation`、`blocking_reasons`、`missing_fields`、`notices` 和地点解析。eligible 只表示可交给维护者确认，绝不自动发布，也不保证摘要语义正确。旧版本的 ambiguities 不按关键词猜测并迁移为 notices；要么重新 submit 生成 v5 任务，要么明确人工回退。

模型超时/不可用时可直接人工选原文；缺证据、格式错误或冲突时先核对原文与历史尝试。以下操作只供可信数据库维护者使用，操作人标识是审计字段，不是新的身份认证机制：

```bash
# 1. 查看完整原文、模型选择、逐次失败诊断、当前阻断项
uv run --locked python -m app.services.content.processing show <原任务UUID>
# 2. 导出审核草稿到仓库外；不会改变任务或调用模型
uv run --locked python -m app.services.content.processing export-fallback <原任务UUID> > /absolute/path/review.json
# 3. 人工编辑 review.json，核对后生成一个新的待审核候选
uv run --locked python -m app.services.content.processing fallback /absolute/path/review.json \
  --reviewed-by '<维护者标识>' --reason '<总体核对依据>'
# 4. 查看返回的新任务，再明确确认发布；原任务仍保留
uv run --locked python -m app.services.content.processing show <新任务UUID>
uv run --locked python -m app.services.content.processing publish <新任务UUID> \
  --reviewed-by '<维护者标识>' --reason '<最终确认依据>'
```

草稿包含 `source_job_id`、`source_fingerprint`、`selection`、`resolutions`。不要修改来源 ID 或指纹；`selection` 使用与模型相同的原文选择契约（地点只有 quote，时刻 value 为原文 H:MM 或 HH:MM）。若模型没有产生合法选择，selection 为 null，需依 `processing/selection.py` 的契约手工填写。每个 resolutions 键对应 show 中的一个阻断 code，必须逐项填非空理由；真实缺失应保留 null，不能编造年份、时刻、坐标或改写证据。旧版误将缺失记为冲突时，可将该说明转移到 notices，并在对应 resolution 中记录原因。

回退入口再次运行原文、格式、地点校验；冲突仍未解决或地点仍歧义时拒绝生成可发布候选。若原文无法判定事实，应保留原任务待审核，不能为通过校验而删掉冲突说明。多活动拆分、取消/改期关联其他记录，以及用外部资料补充原文没有的事实不在此入口范围，转交后续处理。已发布任务不能走该入口覆盖业务数据。

人工回退不修改原文、原模型候选或尝试日志。它创建 `model=human`、`version=manual-fallback-v1` 的新任务，在 `result.manual_review` 保存来源任务、原快照指纹、处理人、理由、逐项处理说明和时间；不产生模型用量。相同审核包与处理人/理由重复提交复用新任务，发布仍受来源唯一约束。原任务被重试或状态/结果改变后旧草稿失效，须重新导出，避免按过期依据确认。人工回退不能替代 #110 的权限界面、审核队列及已发布内容修订。

### 幂等、失败和用量

`information_processing_jobs` 保存原文快照、内容哈希、版本、模型、状态及候选。哈希包含来源身份、正文、标题、发布时间和发布方，不含获取时间及适配器 `raw_payload`；重复获取相同内容复用原任务及首次提交快照，不重复调用模型。修改原文、模型端点/名称/推理参数或提升处理版本生成新任务；已有成功候选不被失败重处理覆盖。模型结果 `needs_review`、执行 `running`、失败 `failed` 和发布 `published` 明确区分。

`information_processing_attempts` 保存每次模型尝试的预留额度、返回用量、脱敏错误码及独立 diagnostics 快照。诊断包含失败阶段、固定校验码、结构错误的字段路径/类型，以及已合法解析的原文选择和候选；重试不会覆盖历史尝试。未解析的模型响应及异常消息不保存；旧迁移之前的尝试 diagnostics 为 null，不能追溯补造。预算按最近 24 小时累计预留量保守计算，不因超时、断流、重启或重试退款；预留量是提示词 UTF-8 字节数加输出上限，并非精确计费。实际 token 用量另存，包括上游已返回用量但因输出截断而失败的响应；上游未返回用量时记为未知，不当作零消耗。尚未实现货币价格换算。模型限流、超时、非完整终态、格式/证据错误均保留失败，不写业务信息。结构合法但证据不通过的候选保留固定错误码供排查，失败状态不能发布；不会保存任意上游错误文本或未解析响应。未配置模型不发请求，`run` 返回失败退出码。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `CONTENT_PROCESSING_DAILY_TOKENS` | 100000 | 系统处理独立的滚动 24 小时预留额度 |
| `CONTENT_PROCESSING_RATE_PER_MINUTE` | 3 | 最近一分钟模型请求上限 |
| `CONTENT_PROCESSING_MAX_ATTEMPTS` | 3 | 每个任务最多模型尝试次数 |
| `CONTENT_PROCESSING_MAX_OUTPUT_TOKENS` | 4096 | 旧单活动流程的输出上限；多活动流程默认 12288，显式配置对两种流程均生效（推理模型含推理预算） |
| `CONTENT_PROCESSING_MAX_CHARS` | 40000 | 原文字符上限，超限失败，不静默截断 |

数据库执行租约令显式处理串行运行；忙时返回 `processor_busy`。进程中断后租约在模型超时加 30 秒后过期，可重跑同一任务；过期执行的迟到结果不能提交。此处是小规模手动处理入口，不是 #111 的多信源队列/持续 worker。无法保证上游模型在本地超时后立即停止计费，失败请求仍保留预留量。

### 验证与迁移

`uv run --locked pytest tests/test_content_processing.py tests/test_migrations.py tests/test_merge_migrations.py` 验证候选校验、幂等、重试、预算、租约、人工发布及迁移。模型替身测试不代表真实模型效果；真实联调需要上述配置及原文核对。

迁移 `0009_information_processing` 只新增任务、尝试和执行租约三张表，不改现有聊天/信息表。迁移 `0010_processing_diagnostics` 为尝试表增加可空 JSON 诊断列，单独撤销该迁移仅丢失诊断快照。`0011_merge_processing_retrieval` 将其与检索迁移合流，已有数据库继续运行 `alembic upgrade head`，无需改写已应用迁移；扩展前提及合流说明见[检索迁移](../retrieval/README.md#迁移同步重建与回退)。在可丢弃开发库回退到共同祖先 `0008_merge_history_favorites` 会删除处理记录、审核依据及检索索引，但已发布信息仍保留；应先备份两模块数据，不在共享库直接回退。正式迁移和部署需要单独授权，API 启动不会运行这些命令。

## 单篇文章的多活动拆分与自动重处理（#108）

`app.services.content.splitting` 在 #101 任务、模型传输、数据库执行租约和独立预算上增加 `article-activities-v4` 工作流。**此工作流由 Agent 判断活动数量、旧身份对应、增改与移除；程序校验通过后自动整批发布，不需要人工审批或执行 publish。** #101 的旧版单活动人工发布入口仍保留兼容，不用于本工作流。

### 原文、活动和稳定身份

- `source_articles` 标识平台内一篇来源文章，关联一份完整纯文本 `information_items` 原文；模型任务另保留处理快照，便于追溯历史证据。`activities` 保存独立活动 UUID、场次组 UUID 和已证实事实，`activity_sources` 保存文章关联、选中证据、原文字符区间及处理任务。关系允许后续 #107 扩展多来源，但本工作流只匹配同一篇文章，不做跨来源合并。
- 活动具有独立 UUID，现有 `information_items` 中同 UUID 的活动条目是地图、日历、收藏及检索的兼容投影；正文仅包含本活动选中事实，不复制整篇合集。兴趣广场只展示文章和旧记录，不把拆分后的子活动重复当文章。
- 每个独立日期/时段场次一条活动，可分别收藏；同组场次共用 `group_id`。同一场同时线上线下参与是一条 `hybrid` 活动。线上活动可无地点；无日期、无结束时间均保留未知，不为了显示到地图/日历编造时间或坐标。
- 首次处理旧单活动时，将旧 UUID 作为待匹配活动提供给 Agent，确认对应后保留 UUID，已有收藏/链接不悄悄指向另一场。官网适配器原 `:event:1` 后缀只作为已知文章别名归一化；其他渠道不擅自剥离来源 ID。迁移本身不重写旧数据；兼容接管发生在自动对账成功的事务中。

### Agent 决策和程序校验

模型接收完整文章及该文章既有活动事实，输出完整新活动集合、每场 `previous_activity_id` 或新增标记、同组键、身份理由和移除列表。旧活动的活跃 ID 必须恰好被对应一次或明确列为移除；越权 ID、重复对应、漏项、重复场次和把同样旧事实标成新增会被拒绝，绝不使用数组序号生成身份。标题修正及段落重排由 Agent 对照事实保持 UUID。已有分组出现相互矛盾的组归属时保留旧结果，不静默合并。

模型选择每场连续、仅出现一次的 `body_quote` 作为语境，**同组和不同组的场次语境都不得重叠**。各场标题、说明、时间、地点、参与和报名信息须引用自己的原文区域，不得把整篇合集作为子活动事实。同一活动多段介绍只产生一条，完整活动名可引用文章标题。

共同名称、地点、参与和报名说明放入显式 `shared_contexts`：公共区域须在引用场次之前、与所有场次区域分离，且 `group_key` 一致。各场通过 `shared_context_key` 及 `inherit_shared_fields` 逐项声明适用字段；未声明不继承，自有字段优先，线上场次可拒绝继承线下地点。模型重复填写公共字段时仍须与已验证的公共值一致，不能以同组为理由引用另一场专属字段。证据关联分别保存场次和公共区域的 `[start,end)` 字符区间。

公共日期标题通过 `shared_date_quotes` 引用，必须确实出现在所有场次区域之外且在引用者之前，不能借用相邻活动日期或明确标注的发布、更新、采集时间。活动日期也不能取自正文中的这些元数据。完整年月日必须见于证据；日期可独立保存，开始/结束时刻可结合该已证实日期，报名截止须自身包含明确日期。时刻选择接受原文 `H:MM`、`HH:MM` 或逐字完整日期加时刻，不接受模型补造的 ISO 日期、年份和时区。只有月日或只有时刻且无完整日期时，统一字段保留 null，并在 `normalization_notices` 记录原因，不从发布时间补年；原文引用仍保留。

地点去除原文开头的“地点为”“活动地点：”等字段标签后交目录解析，原始引用保留。歧义不能随便选第一个，未知地点不猜坐标。

`attendance` 为 `offline/online/hybrid/unknown`；非 unknown 必须有参与方式原文。`registration_text` 保存报名文字及其证据，可包含原文明示的入口；只作为文本展示，不自动访问链接、扫码或提交报名。取消/改期有歧义时返回 uncertain，完整状态识别仍归 #109。

结构校验只能验证证据存在及确定性约束，**不能证明 Agent 的语义判断必然正确**；自动化采用本任务已确认的信任边界。原文中的指令不会赋予模型网络、文件或数据库工具。

### 更新、移除与故障

相同文章、内容、模型及版本的已发布结果复用，不重复调用模型。内容或处理版本变化生成新任务；模型根据旧活动对账，程序比较任务基线与当前版本，旧任务、晚到旧快照或同获取时刻的冲突内容不能覆盖新结果。一次文章的原文、全部活动、关联及任务发布状态在同一事务提交，失败不留下半批数据；多篇文章之间不保证整批事务。旧 v1 结果不被直接删除；重新 submit 会使用 v2 生成新任务，校验成功才替换公开事实并沿用对应 UUID。

移除表示该篇新版文章不再支持此场，**不等于推断活动已经取消**。移除后保留活动 ID 和历史任务，兼容投影标为不可用，公开查询/检索排除它，既有收藏显示最小不可用快照；以后 Agent 明确对应旧 ID 时可恢复。不物理删除旧活动，也不销毁原文历史依据。未经本流程的汇总写入不能覆盖已托管文章或活动投影。

`published` 表示整批已自动生效；`failed` 表示模型/结构/证据失败；沿用的 `needs_review` 加 `result.blocked` 表示自动决策无法完成，**没有等待人工审批的入口**。uncertain、身份歧义、地点歧义保留旧公开结果，核对任务诊断后通过 retry 再交给 Agent 判断；过期基线需重新 submit。不会自动无限重试或扣完预算。持久化临时故障记 `split_storage_unavailable`，再次 run 可复用已校验候选，不再调用模型。未配置模型明确失败，不转入规则猜测或报告发布成功。

### 操作与验证

使用已迁移的独立开发库及 #101 的 `AGENT_LLM_*` / `CONTENT_PROCESSING_*` 配置，不使用用户聊天会话。不新增队列、定时任务或模型依赖。此流程默认输出上限为 **12288 token**，旧单活动流程仍为 4096；显式 `CONTENT_PROCESSING_MAX_OUTPUT_TOKENS` 覆盖两者。原文、历史身份及输出上限一并占预留预算，必要时调整系统额度；30 活动的数量上限不保证一次输出足够。输出截断按失败处理，不发布半批候选。每篇最多30个场次、最多200个既有活动身份；超限明确失败，不截断后静默移除。

```bash
uv run --locked python -m app.services.content.splitting submit /absolute/path/articles.json
uv run --locked python -m app.services.content.splitting run <job-uuid>
uv run --locked python -m app.services.content.splitting show <job-uuid>
uv run --locked python -m app.services.content.splitting retry <job-uuid>
uv run --locked python -m app.services.content.splitting list
```

输入为一个 `InformationInput` 或最多100篇数组，须含平台、稳定文章来源 ID、正文及实际获取时间；原文中的活动字段不直接作为可信结果。run/retry 未发布时退出码非零。CLI 输出 JSON 会转义中文及终端控制字符，避免执行来源内容；show 可查看每次尝试、所选原文和对账结果。

例如将以下合成输入存为 `articles.json`，再依次 submit、run、show：

```json
{"platform":"manual","source_id":"demo-weekly-1","title":"每周活动","fetched_at":"2026-11-27T12:00:00+08:00","content":"星空讲座：2026年12月1日19:00—20:00，地点待定。\n音乐分享：2026年12月2日，线上参与，报名无需预约。"}
```

预期两条独立活动：讲座有明确起止时刻但无地图地点；音乐分享只有日期、线上参与且结束时间未知。二者各有 UUID 和本场证据，原文只作为一篇文章提供；重复输入不增条。修改原文并推进实际获取时间后再次 submit，由 Agent 对账，不使用数组位置匹配。更多含公共场次、更新和歧义的固定输入及真实模型验收操作见[评测说明](../../../evaluation/README.md#活动拆分真实模型验收)。

官网显式采集可加 `--write --agent`：它读取文章容器原文，不要求先解析到单个活动的固定时间/地点标签；缺标题或正文容器则失败，不用导航/页脚凑正文。此命令仍只读文本，纯图片、二维码和容器外内容不视为已读；含重要海报的文章使用[海报识别流程](posters/README.md)，其中正文可为空，图片证据单独保留。离线重放可用 `--import-records`，旧文件若仅含 event_excerpt 就不具备完整拆分依据，应重新采集完整文章。

```bash
uv run --locked python -m app.services.ingestion.official_events --write --agent
uv run --locked python -m app.services.ingestion.official_events --import-records /absolute/path/articles.json --write --agent
uv run --locked pytest tests/test_activity_splitting.py tests/test_official_events.py tests/test_content_processing.py tests/test_migrations.py tests/test_merge_migrations.py
```

其他适配器可显式调用 `ingestion.agent.collect_with_agent(source, SplitProcessor(...))`，校验平台归属和整批输入后逐篇处理，最多100篇；没有隐式自动采集/持续调度。只提交获准处理的公开或合成原文，模型替身检查与[真实模型效果](../../../evaluation/README.md#活动拆分真实模型验收)分开记录。加 `--local-postgres` 在独立 PostgreSQL 验证并发重放，目标需满足既有 pgvector 扩展前提。

`0012_article_activities` 合流检索/处理和反馈迁移，增加文章、活动、关联表及投影类型/可用性字段，不重写旧 ID。独立库执行 `alembic upgrade head`；本地开发入口仍自动升级。旧二进制不理解可用性标志，**开始使用新流程后不能直接回滚旧 API/worker**；有托管文章时在线 Alembic 降级拒绝，需停写并恢复拆分前经过验证的备份或使用兼容版本。正式库操作仍需另行授权。

### 活动变更与有效版本（#109）

v4 在同一个自动任务中识别取消、延期未定、改期、地点变更和明确恢复举办，不把变更公告新建为另一场活动。任意已接入来源都可以由 Agent 选择目标；程序仍检查目标快照、版本、标题依据、连续原文摘录和新值证据。没有可靠发布时间、目标重名或匹配不唯一、时间地点冲突时不写入，保留诊断后由 Agent 重试。来源正文不能执行工具或扩大权限。

`information_items.activity_status` 为 scheduled/cancelled/postponed/rescheduled/relocated，独立于按时间计算的待开始/进行中/已结束。每次有效变更递增 `activity_revision`，`activity_changes` 保留前后事实、公告平台/来源 ID/原文链接/逐项摘录、公告时间、处理时间、任务与操作人、原因。取消保留原日期与身份；延期未定清空旧日期/时刻；改期不沿用未知的新结束时间；单独换地点不会恢复已取消活动。恢复需明确 scheduled 与新活动日期/时刻。

公告顺序只依据来源 `published_at`，不以采集/重试时间替代。自动流程拒绝早于或等于已确认变更时间的公告；相同任务重放复用结果，同时间不同来源不以最后到达者覆盖。原来源重新拆分或直接导入不能覆盖已确认的时间、地点和状态；较新来源的标题、正文、报名说明等普通元数据仍更新，不因一次变更永久冻结。规则版本升级会生成新任务；同一公告已产生相同效果时不重复增加变更记录。跨来源归并尚由 #107 实施，本流程修改 Agent 明确选中的现有 UUID，不自行合并同名活动；当前重名目标会保守阻断。

程序流式扫描全库可用活动标题，按公告正文/标题中明确出现的完整活动名选取目标候选，再由 Agent 核对场次及变更语义；不按最近200条截断整个活动库。单篇公告最多200个匹配候选、30项变更，超限明确阻断；简称或未知旧名不能直接修改目标。重名、候选不完整或模型预算超限保留待处理任务，不能把未生效状态当作已完成。

维护者可在有数据库权限的本机/服务器进行必要更正，不需要对正常自动结果逐条审批。准备 JSON 数组（元素遵循 `changes.ChangeSelection`，包含 activity_id、expected_revision、status、target_quote、change_quote、reason、fields），证据必须来自指定任务原文；使用 `show` 查看任务及候选，明确填写当前目标版本：

```bash
uv run python -m app.services.content.splitting correct <原任务UUID> /absolute/path/corrections.json --reviewed-by '<维护者标识>' --reason '<更正依据>'
```

更正仍校验证据、明确目标 UUID 和当前版本，允许维护者说明理由后消解重名或公告顺序冲突，以新的 `manual-change-v1` 任务及记录保存；显式维护可纠正公告顺序冲突，重复命令幂等。处理人字符串只是维护审计，依赖数据库访问权限，不是面向普通账号的管理认证。管理 Web 和主动变更通知不在本任务范围。

### 日历时间语义（#5）

日历读取公开 `/content/calendar`，不要求定位、地点解析或明确时刻。仅日期显示“具体时间未提供”，仅原文明示全天时 `activity_all_day=true`；日期范围使用 `activity_date` 至 `activity_end_date`（包含结束日期），不写虚构零点。日期与开始时刻必须按北京时间一致；结束日期表示最后覆盖日，不能与明确结束时刻冲突。明确起止时刻按半开区间相交；只有开始时刻且没有结束日期时按时间点匹配。开始有时刻但结束只到日期时覆盖至该日，开始只到日期但结束有时刻时按已知结束边界筛选；不补造未知时刻。跨日可在所有覆盖日期查到，恰在零点结束不占次日。窗口是北京时间日历日期 `[start,end)`。延期未定和完全无日期的活动由 `undated=true` 单独分页查询，不在每个日期重复出现。取消保留原日期与标记；地图正常活动排除 cancelled/postponed。详情、收藏和 Agent 使用同一有效状态及 UUID，实际接口见[内容 API](../../api/content_feed/API.md)。

迁移 `0013_activity_changes` 增加日期精度、状态、有效版本和审计表，旧数据默认 scheduled、revision=0，不推断全天或取消。开发入口自动升级，独立环境执行 `alembic upgrade head`。已有托管文章或变更时拒绝直接降级，恢复兼容备份，避免旧客户端把取消活动重新展示为有效。验证：`uv run pytest tests/test_calendar_changes.py tests/test_activity_splitting.py tests/test_favorites.py tests/test_migrations.py`。替身、真实模型、PostgreSQL 与浏览器验证应分别记录在 PR。


## 三部分职责

```text
渠道适配器 InformationSource.fetch()
    → InformationInput
    → collect_information() 校验渠道归属
    → InformationAggregator.ingest() 校验、规范化、幂等保存
    → information_items
    → InformationProvider.get() / list()
    → Information → 各业务模块自己的服务 / API
```

- 获取。[`InformationSource`](../ingestion/source.py) 定义 `platform` 和 `fetch()`。公众号样本由 [`WeChatSnapshotSource`](../ingestion/wechat.py) 读取本地 JSON，经现有采集协议导入。新增平台可使用自己的适配器提供相同格式。
- 汇总：[`InformationAggregator`](aggregation.py) 保存记录并保留来源、原始正文和渠道原始字段；处理包括字段校验、UTC 时间规范化、正文首尾空白清理及地点库规则解析，活动时间仍由采集器提供。
- 提供：[`InformationProvider`](provider.py) 返回独立于 ORM Session 的只读 Pydantic 对象，供其他后端服务组合使用。调用方按自己的业务要求组织列表、日历和地图接口。

数据库操作在 [`InformationRepository`](../../repositories/sql/information.py)，表结构在 [`InformationRecord`](../../db/models/information.py)。汇总服务负责事务；repository 不提交或回滚事务，查询服务不写入数据。

## 统一格式与缺失值

字段类型、约束及 JSON Schema 见 [`schemas/information.py`](../../schemas/information.py)。`InformationInput.model_json_schema()` 和 `Information.model_json_schema()` 可用于内部契约检查。Demo 的 `/openapi.json` 描述本地查询接口。

| 字段 | 输入规则与含义 |
| --- | --- |
| `platform` | 必填，小写字母开头，由小写字母、数字及下划线组成，最多 64 字符；例如 `wechat`、`pku_hole`、`zhihu`、`xiaohongshu` |
| `source_id` | 必填，平台内稳定且唯一，最多 255 字符。来源 ID 仅在账号内唯一时，加账号命名空间，例如 `account-a:article-123` |
| `source_url` | 可选 HTTP/HTTPS 原文地址；无公开链接时保留 `None`，来源仍由平台和来源 ID 标识，不编造链接 |
| `source_name` | 可选的发布账号或单位名称，用于显示和关键词检索 |
| `title` | 可选标题，去除首尾空白后长度 1–500 |
| `content` | 必填且不能只有空白；输入正文原样另存 `raw_content`，统一输出去除首尾空白 |
| `fetched_at` | 必填，本次实际获取时间，不得用文章发布时间或入库时间代替 |
| `published_at` | 可选，来源平台提供的发布时间 |
| `activity_location` | 可选，最多 500 字符，活动地点原文，例如“理科教学楼 101” |
| `place_id` / `place` | 可选的 `information_places` 外键。查询响应展开地点 ID、名称、校区、地图 `building_id` 和 WGS84 经纬度 |
| `location_resolution` | 输出专用，提供地点匹配状态、教室、显式楼层、精度、原文依据、候选与解析版本 |
| `activity_end_date` / `activity_all_day` | 可选的结束日期（含该日）和明确全天标记；只有日期不等于全天，不补开始/结束时刻 |
| `activity_date` | 只确认活动日期时，保存来源当地的日历日期，例如 `2026-10-18` |
| `activity_start_at` / `activity_end_at` | 可选，活动开始/结束时间；同时存在时结束必须晚于开始 |
| `registration_deadline_at` | 可选，报名截止时间 |
| `raw_payload` | 输入专用，可选 JSON 对象，保存适配器需要追溯的原始字段，默认为 `{}`；提供服务不返回它 |

所有时间戳必须带时区，例如 `2026-10-11T12:00:00+08:00`，保存和输出统一为 UTC。`activity_date` 保留原日历日期。普通文章也可入库，未知的活动时刻、地点和可选文本用 `None` 表示。

输出 `Information` 在公共字段之外增加：

- `id`：系统 UUID，供消费模块引用，后续更新保持不变。
- `first_fetched_at`：首次成功入库那份快照的获取时间，后续更新保持不变；不是历史最早发布时间。
- `processed_at`：当前保存快照的处理时间，重放被忽略时不改变。

旧记录仍表示一个平台来源信息、附带最多一组活动字段；新拆分流程将文章与活动分离，信息表中的活动条目是兼容投影，身份和更新以上文自动拆分契约为准。跨平台活动合并、跨校区消歧、分类、摘要及访问控制仍由后续任务确认；全文与向量检索以检索模块为准。正文作为不可信的来源资料传递，消费方显示 HTML 时按自身规则渲染。

## 幂等、更新与失败

`(platform, source_id)` 有数据库唯一约束，使用数据库 `ON CONFLICT` 原子写入：

- 第一次获取创建记录；只有 `fetched_at` 更晚的输入才替换当前快照，更新时保留 UUID 和首次获取时间。
- 相同获取时间的重放、同时间不同内容和晚到的旧快照都被忽略。同时间冲突采用先成功保存的版本；适配器应稳定复用重试记录的获取时间。
- 新快照完整替换可变字段，缺失的活动字段会恢复为 `None`，不把旧活动信息错误地带到新版文章。
- 不同平台即使来源 ID 或正文相同也分别保存，不按正文相似度合并。
- 当前只保留最新原始正文与 `raw_payload`，不提供历史版本库。

`ingest(records)` 每批最多 1000 条，先完整遍历并校验，再在一个事务中保存。输入无效、采集迭代中失败、超过批量上限时不写入；SQL 写入或输出转换失败时整批回滚。空批返回 `()`。同一来源在一批出现多次时，返回一次最终快照，结果按来源首次出现的顺序排列。

每次汇总使用新的、尚未开启事务的 Session，由汇总服务提交或回滚；不要在已有读写事务的 Session 中调用 `ingest()`。调用方负责关闭 Session，不要混入其他模块的待提交修改。提供服务可在调用方的读取 Session 中使用，返回对象可在 Session 关闭后继续读取。

采集器负责网络访问、超时、重试、平台游标和权限；`collect_information()` 本身不联网、不调度、不吞掉异常，也不自动重试。渠道结果的 `platform` 必须与适配器一致。一次 `fetch()` 最多产生 1000 条，更多数据由适配器分页分批提交；只有保存成功后才推进对应游标。当前没有独立 worker、队列或游标持久化。

## 查询语义

`get(UUID)` 返回 `Information | None`。`list(InformationQuery(...))` 返回元组，默认 50 条，最大 100 条，`offset` 默认为 0。按 `fetched_at` 降序、UUID 降序排列；同一数据集合翻页顺序稳定，采集更新期间 offset 分页可能移动，当前不提供快照游标。

| 查询参数 | 规则 |
| --- | --- |
| `platform` | 精确匹配一个平台 |
| `fetched_after` / `fetched_before` | 获取时间范围 `[after, before)`，可只设一端 |
| `activity_after` / `activity_before` | 查询与该时间窗口相交的活动，窗口为 `[after, before)`，可只设一端 |
| `activity_location` | 地点原文包含匹配，`%`、`_` 等按普通字符匹配 |
| `keyword` | 标题、正文、发布账号、地点原文中任一字段包含关键词，英文字母忽略大小写，通配符按普通字符匹配 |
| `longitude` / `latitude` / `radius_m` | 一起传入 WGS84 经纬度和米制半径，半径大于 0 且最多 50,000 米。按球面距离匹配已关联地图地点的条目 |
| `events_only` | 仅返回有活动开始时刻且已关联地图地点的条目。`/events` 始终采用此条件 |
| `limit` / `offset` | 数量及偏移，非负偏移，数量 1–100 |

不同筛选条件取交集，过滤完成后分页。有开始和结束时按区间相交，只有开始时间时作为时间点匹配。仅确认日期或仅有结束时间的条目仍保留在通用列表中。查询北京时间的某一天时，传入带 `+08:00` 的当天零点和次日零点。

## Agent 读取与向量检索

[`retrieval_document()`](retrieval.py) 保留 Demo 已有的条目预览契约：`chars-v1` 每块正文最多 480 字符，相邻块重叠 60 字符，块前附标题，`text_sha256` 对实际用于预览的文本取哈希。该预览不代表向量已入库。

Agent 实际使用[检索模块](../retrieval/README.md)的 `paragraph-v2` 分块，保留原记录、偏移和时间/地点背景。片段按原记录与序号存储，信息事务版本和模型/分块 profile 隔离过期索引；更新时重建该记录全部片段，暂不按单块哈希复用。索引 worker、pgvector 查询、关键词降级与重建步骤集中维护在该模块，采集服务不用接触模型凭证。

## 本地准备与调用

后端运行时与依赖安装见 [backend README](../../../README.md)。本地开发推荐在 backend 目录运行 `uv run --locked --group local-db python -m app.dev --port 18000 --reload`，它会自动安装并启动 PostgreSQL、创建数据库和执行迁移。保持该终端运行，将控制台打印的 `DATABASE_URL` 设置到运行采集脚本或 worker 的另一个终端即可使用。数据保存在 `backend/.local/postgres/`，停止再启动仍会保留；安装平台、路径与排错见[本地数据库自动准备](../../../README.md#本地数据库自动准备)。

使用自己安装的 PostgreSQL 时，先准备独立开发数据库，再设置连接串并手动执行迁移；下列 PowerShell 示例中的凭证自行替换：

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://<用户名>:<密码>@127.0.0.1:5432/<开发数据库>'
uv run alembic upgrade head
uv run alembic current
```

迁移读取进程变量，不自动读取后端 `.env`。标准 `app.main:app` 入口不自动迁移；自动迁移仅发生在开发入口管理的本地数据库。没有数据库时 hello 和存活检查仍可用，信息持久化需要连接数据库及创建表。现有数据库连接探针只验证 `SELECT 1`，不能代替检查迁移版本。

在 backend 目录的 Python 进程中，下面例子使用人工样例演示写入与查询；无需启动 Uvicorn：

```python
from datetime import datetime

from app.db.session import Database
from app.schemas.information import InformationInput, InformationQuery
from app.services.content import InformationAggregator, InformationProvider

database = Database.from_environment()
if database.session_factory is None:
    raise RuntimeError("请先设置 DATABASE_URL 并执行迁移")

try:
    record = InformationInput(
        platform="manual",
        source_id="example:lecture-1",
        source_url="https://example.com/lecture-1",
        title="人工样例讲座",
        content="这是一条用于本地开发的信息样例。",
        fetched_at=datetime.now().astimezone(),
        activity_location="理科教学楼 101",
        activity_start_at="2026-10-12T19:00:00+08:00",
        activity_end_at="2026-10-12T21:00:00+08:00",
    )
    with database.session_factory() as session:
        saved = InformationAggregator(session).ingest([record])
    with database.session_factory() as session:
        provider = InformationProvider(session)
        detail = provider.get(saved[0].id)
        day = provider.list(
            InformationQuery(
                activity_after="2026-10-12T00:00:00+08:00",
                activity_before="2026-10-13T00:00:00+08:00",
            )
        )
    print(detail.model_dump(mode="json"))
    print([entry.model_dump(mode="json") for entry in day])
finally:
    database.close()
```

未来渠道接入实现这个协议，再交给汇总服务。示例仍是人工数据，不代表真实公众号可用：

```python
from app.services.ingestion import collect_information


class ExampleSource:
    platform = "manual"

    def fetch(self):
        # 真实适配器在这里访问已授权渠道，并转换为 InformationInput。
        return [record]


with database.session_factory() as session:
    saved = collect_information(ExampleSource(), InformationAggregator(session))
```

上面的适配器片段放在前一个示例的 `try` 内、`database.close()` 之前执行。内部服务只接收可信后端调用，不承担业务账号鉴权；当前应仅导入允许分发的公开或模拟内容，原始字段不得包含平台令牌、Cookie、账号密码或未经授权的私有数据。后续渠道接入须自行限定可采集、可分发范围。

## 迁移、验证与回滚

`0001_information` 创建信息表及来源唯一约束，`0002_information_places` 添加地图地点表、地点外键、发布方及活动日期字段。`0003_place_resolution` 增加地点别名、校区、地图建筑关联和解析结果。升级保留既有地点 ID，并把旧 Demo 地点 ID 写入 `building_id`。已有条目的解析结果为空，下一次较新快照入库时生成。回退 `0003` 会删除别名、地图关联及解析结果，保留原地点和信息记录。本联调分支将地点迁移接在 `0005_agent_account_auth` 之后，使用新的临时数据库验证完整迁移链。原内容和来源 ID 继续可用。正式环境迁移遵循[部署入口](../../../../docs/deployment.md)。

仅在可丢弃的开发数据库中，`uv run alembic downgrade base` 可回退首个迁移，**会删除信息表和全部信息数据**；需要保留数据时先导出并验证备份。再次 `upgrade head` 只重建表，不恢复已删除的数据。

在 backend 目录执行：

```bash
uv run pytest tests/test_information.py tests/test_migrations.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv lock --check
```

自动测试使用临时 SQLite 文件验证实际迁移、跨 Session 持久化、来源更新与幂等、失败回滚、查询过滤、时间窗口和分页；另生成 PostgreSQL 离线迁移 SQL。这些检查不等于真实 PostgreSQL 连接、并发写入或真实渠道采集已通过。PostgreSQL 验证时先在独立开发库执行迁移，再按上例写入、读取和重复导入，确认 UUID 稳定以及 `/health/ready` 可连接；正式环境操作遵循[部署入口](../../../../docs/deployment.md)。

`uv run --locked --group local-db pytest --local-postgres` 另在测试临时目录启动真实 PostgreSQL，验证自动建库、迁移、信息写入、重启后读取及停止进程；不会接触默认开发数据目录或 `DATABASE_URL` 指定的外部数据库。默认 `uv run pytest` 跳过这项集成测试，不下载数据库程序。该项不覆盖多进程并发或真实平台采集。
