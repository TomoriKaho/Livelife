# 活动海报文字与二维码

内部 CLI/服务支持维护者明确获准处理的公开海报及本地文件，不提供用户上传 API，也不自动遍历网页。文字识别使用本地 RapidOCR 3.10、中文 PP-OCRv5 mobile 和 ONNX Runtime；二维码使用本地 OpenCV 多尺度检测，语义提取沿用 `AGENT_LLM_*`，图片不发送给模型服务。普通文本流程继续使用[活动自动拆分](../README.md#单篇文章的多活动拆分与自动重处理108)。

## 数据与处理边界

```text
明确授权的图片清单 → 限域 HTTPS 下载 / 本地读取 → 格式、体积、像素校验
 → SHA-256 原件 + 来源/授权观察记录
 → 本地 OCR/二维码任务（缓存、版本、尝试、CPU 预算）
 → 识别质量门槛 → 正文/各图片独立证据 → 现有 Agent 活动拆分与版本对账
 → 冲突与证据校验 → 自动生效 / 保留待处理
```

- 仅处理获准的公开内容；授权说明是可信维护者的操作记录，不替代来源许可。默认不允许任何下载域名，逐一配置图片实际主机，不使用 `*.pku.edu.cn` 通配。每次重定向重新校验 HTTPS、域名和公网地址；连接固定已校验 IP 并保留 TLS 主机验证，不携带账号 Cookie、代理凭据或自动登录。不得绕过登录、验证码或访问限制。
- 原件在 `POSTER_STORAGE_DIR/images/<sha256>`，模型在同目录 `models/`；SQL 的 `poster_assets`、`poster_sources` 保存格式、尺寸、来源文章、图片 URL、获取时间、处理授权和删除依据，不记录本地导入文件的绝对路径。默认路径位于被忽略的 `backend/.local/posters/`。该目录不是静态文件目录，不能挂到公开 Web 路径。
- 默认保留原件直至维护者明确删除，并按来源许可选择存储环境；数据库和原件目录共同备份。`delete-original` 删除单个原件并留下墓碑，新导入、处理和发布不能复活该原件；已生成的公开内容和历史识别审计不会因此自动撤回。内容撤回沿用内容维护流程，不能用删除原件替代下架。
- 同一 URL 默认复用已有原件，避免重复下载；来源图片可能原址更新时，明确 `submit --refresh`。内容相同的图片共用识别任务，来源文章与授权观察独立保存；原件变化、OCR 模型/文件指纹或识别规则变化产生新任务。纯文本 worker 不能覆盖已经包含图片证据的文章，后续更新仍走本流程。
- 每个事实摘录必须完整属于正文、同一图片或同一二维码；图片证据保留 SHA-256、识别任务/结果指纹、行号、像素四角和源文本区间。相邻图片内的多行可共同作为证据，跨正文/图片拼接、重复短语导致来源不唯一时阻断。文章标题单独标记 `source_title`，不能冒充图片文字。图片坐标以存储原件为准，带 EXIF 旋转的输入应先由维护者规范化后重新导入。
- 模型比较正文与图片的活动身份、时间和地点，不得任取冲突的一方；程序另对明确标注的日期、时刻和地点做保守冲突检查。高置信度不代表 OCR 或语义绝对正确；证据检查不能代替真实质量评估。
- QR 只解码与记录，不打开、不探测、不调用其 URL。HTTP/HTTPS 文本可成为带二维码坐标的报名候选，但不能声称链接已验证；其他载荷只留在内部识别记录，不作为链接/指令执行。解码失败、检测器冲突或文字提到扫码但未检测到码时保留待处理，不编造链接。
- 未给年份、时刻、结束时间等保持未知；只有日期不转为全天或补零点。原图有数字但现有提取器不能可靠组合布局时仍保留未知，可用有审计的人工转录回退。

## 安装与配置

在 `backend` 执行，使用独立开发库；正式环境启用仍需负责人授权：

```bash
uv sync --locked --group posters
uv run --locked alembic upgrade head
uv run --locked --group posters python -m app.services.content.posters prepare
```

迁移 `0021_poster_media` 新增原件和来源表，识别及语义任务复用 #101 的任务/逐次尝试/执行租约。本地开发启动入口自动迁移；独立库在运行 worker 前升级。降级会删除媒体索引及授权/删除记录，磁盘原件不会自动删除，历史任务里的媒体引用也不再能重放；需先停用 worker 并备份数据库和目录，不把降级当作文件清理方式。

`prepare` 显式准备检测、方向、文字识别三个阶段，记录依赖版本、规则和每个模型文件 SHA-256。仅此步骤允许模型组件下载权重；正常识别在子进程中禁用其 HTTP 下载，缺失或指纹变化明确失败。更新依赖/权重后重新 prepare、submit，旧任务不在新识别版本下盲目重试。依赖组不随 API 启动安装，也不要求 GPU 或额外 OCR 服务。采用方案参考 [RapidOCR](https://rapidai.github.io/RapidOCRDocs/main/quickstart/) 和 [OpenCV QRCodeDetector](https://docs.opencv.org/4.x/de/dc3/classcv_1_1QRCodeDetector.html)；模型与依赖的许可随其发布版本保留，公共海报的处理许可另行确认。

| 配置 | 默认 | 用途 |
| --- | --- | --- |
| `POSTER_STORAGE_DIR` | `.local/posters` | 相对 backend 工作目录；生产环境应配置私有持久化绝对目录 |
| `POSTER_ALLOWED_HOSTS` | 空 | 逗号分隔的精确图片 HTTPS 主机，如 `lib.pku.edu.cn,hall.pku.edu.cn` |
| `POSTER_MAX_BYTES` | 8000000 | 单原件下载/读取上限；禁止压缩 HTTP 响应绕过限制 |
| `POSTER_MAX_PIXELS` | 16000000 | 单原件像素数上限；另固定最短边 64、最长边 8000 |
| `POSTER_DAILY_IMAGES` | 100 | 数据库共享的滚动 24 小时识别尝试上限，失败也计入 |
| `POSTER_TIMEOUT_SECONDS` | 90 | 单次本地子进程超时，超时/取消会终止子进程 |

仅接受单帧 PNG/JPEG/WebP；每篇最多 4 张，不接受 SVG、GIF、PDF 或动画。OCR 单次最多 400 行、20 个 QR，进入语义阶段的总文本最多 40000 字符。默认逐行置信度至少 0.90、有足够文字且无未解 QR 才能进入 Agent；艺术字、装饰/徽标误识别可能使整张图片阻断，这是有意保守的首期门槛。每分钟最多 6 次 OCR、每任务最多 3 次识别；重试仍计费。OCR 只计图片与耗时，不伪记 LLM token，语义调用继续受既有内容处理 token/速率/尝试预算约束。上限达到后人工检查并等待窗口，再明确重试，不自动循环消耗额度。

## 导入与运行

准备仓库外或 `.local/` 下的 UTF-8 `poster.json`；`article.content` 是实际正文，可为空，不能用 OCR 覆盖它。`images` 每项提供 `path` 或 `url` 其中之一，正文原链接与图片处理授权必填：

```json
{
  "article": {
    "platform": "pku_library",
    "source_id": "stable-article-id",
    "source_url": "https://lib.pku.edu.cn/hdrl/example.htm",
    "title": "校园讲座",
    "source_name": "北京大学图书馆",
    "content": "",
    "fetched_at": "2026-12-06T10:00:00+08:00"
  },
  "images": [{
    "path": "/absolute/path/permitted-poster.png",
    "authorization": "维护者已确认的公开来源及本环境处理许可依据"
  }]
}
```

```bash
uv run --locked --group posters python -m app.services.content.posters submit .local/poster.json --output .local/poster-jobs.json
uv run --locked --group posters python -m app.services.content.posters run .local/poster-jobs.json
uv run --locked --group posters python -m app.services.content.posters list
uv run --locked --group posters python -m app.services.content.posters show <识别或语义任务UUID>
# 检查错误及预算后重试；已成功阶段复用。质量不佳也可明确重跑，但仍消耗尝试。
uv run --locked --group posters python -m app.services.content.posters run .local/poster-jobs.json --retry
```

submit 仅持久化输入和清单；run 成功后自动进入原有文章/活动公共查询，失败或待处理返回非零。质量阻断时返回识别任务及原因，不调用语义模型；run 清单可中断后重放。清单严格校验版本、来源指纹、任务 UUID 及两组条目数量，不接受额外字段；结构错误返回 `invalid_poster_input`，不输出原始输入、不消耗识别或模型额度。`--output` 直接写 UTF-8，避免不同 PowerShell 版本的重定向编码差异。文件输出和 show 含原始公开资料，仍应放在受控目录，不加入仓库。没有定时抓取或高级审核 Web 页面。

## 人工回退与排错

```bash
uv run --locked --group posters python -m app.services.content.posters export-fallback <原识别任务UUID> --output .local/recognition-review.json
# 人工逐项对照原图修改文字、二维码和四角坐标。不可借此凭空补年份/链接。
uv run --locked --group posters python -m app.services.content.posters fallback <原识别任务UUID> .local/recognition-review.json --actor '<维护者>' --reason '<核对原图的依据及更正内容>'
# 将清单 recognition_jobs 对应项明确替换为返回的新UUID，再 run；不改 observations。
uv run --locked --group posters python -m app.services.content.posters run .local/poster-jobs.json
uv run --locked python -m app.services.content.posters delete-original <sha256> --reason '<原件保留终止依据>'
```

回退不是修改原 OCR 结果，而是创建 `poster-manual-v1` 记录，保留父任务/结果指纹、操作者、依据和新的转录。人工转录的置信度代表核对人的判断，`engine=human` 不作为模型质量成绩；布局日期可在人工转录中规范化，但证据框必须覆盖真实年月日和时刻。文字与 QR 仍需通过相同格式、坐标和完整性检查。操作人字符串不是认证，命令仅供持有数据库权限的维护者使用。正文与图片仍有冲突时不发布，应核实来源并提交正确快照，不用旧的文本 publish 命令绕过图片校验。

`model_not_configured`：OCR 任务先检查 prepare/依赖组；语义任务检查既有 AGENT_LLM 配置。`ocr_models_changed_prepare_again`：核对权重与依赖后重新 prepare、submit。`image_original_missing/changed`：按备份恢复相同指纹原件，不静默换图。`image_explicitly_deleted`：墓碑阻止重新写入，需按许可/保留政策处理，不直接删审计行。`image_budget_exhausted/image_rate_limited`：等待对应窗口；语义 `budget_exhausted/rate_limited` 沿用既有内容预算。失败阶段和每次尝试见 show；子进程异常只保存安全错误码，不输出任意原始异常、凭据或 QR 跳转结果。

## 分阶段验收

```bash
uv run --locked --group posters pytest tests/test_posters.py tests/test_content_processing.py tests/test_activity_splitting.py tests/test_migrations.py
uv run --locked --group posters python -m app.services.content.posters.evaluate --output .local/poster-quality.json
# 配好现有模型后，额外执行两张固定海报的真实语义提取；产生实际模型调用成本。
uv run --locked --group posters python -m app.services.content.posters.evaluate --output .local/poster-quality-agent.json --with-agent
```

[固定校园海报基准](../../../../evaluation/posters.json)只提交公开图片 URL、指纹、少量事实与人工核对的参考框，不提交原图或私人资料。来源发生变化时指纹不一致就停止，先重新核对基准。evaluate 总是在输出目录新建独立 SQLite 库，不使用 `DATABASE_URL`；允许的下载主机固定为这两份基准来源，原件/报告保存在忽略目录。

报告分开记录：原 OCR 的关键文本命中、置信度阻断、二维码解码/与原页面公布链接的一致性、本地耗时；`--with-agent` 在独立库用明确标记的人工参考转录生成回退任务，再验证活动数量、标题、日期/起止、地点与图片证据，并记录真实模型 token。人工回退后语义正确不等于原始 OCR 已可自动发布，也不是大样本准确率或吞吐保证。原始结果中的艺术字漏识、低置信度和缺失字段应如实保留。货币成本取决于已配置供应商价格，程序不臆造单价。
