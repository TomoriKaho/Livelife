# 后端开发

后端使用 FastAPI 和 Pydantic，采用模块化单体。当前提供 `GET /test/hello` 与健康检查，以及账户、内容/活动、地图活动查询、收藏、反馈、偏好、推荐、通知与 Agent 等业务接口，并包含[通用信息系统](app/services/content/README.md)的采集导入、持久化与查询服务。Agent 模型调用只有在环境提供凭证后可用；地点解析和附近查询可通过[本地 Demo](app/services/content/README.md#运行本地-demo)运行。接口索引与共享约定见 [API 入口](../docs/api.md)，整体技术路线见[架构说明](../docs/architecture.md)。

## 后端安装、启动与检查

公开海报采用可选 `posters` 依赖组及显式内部 worker，安装、`POSTER_*` 配置、原件保留、迁移 `0021_poster_media`、重试及分阶段真实验收见[海报识别说明](app/services/content/posters/README.md)。API 启动不会自动下载 OCR 权重或处理图片，普通文本和模型服务配置保持原有入口。

兴趣广场公开内容列表提供 [`GET /content/articles`](app/api/content_feed/API.md)，支持分页、关键词、平台、来源与固定兴趣标签筛选；基础阅读不依赖模型，分类结果由既有推荐 worker 后台提供。

后端使用 Python 3.12（`>=3.12,<3.13`）和 uv 管理依赖，精确依赖版本由 `backend/uv.lock` 锁定。先按 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/) 安装 uv；macOS 已有 Homebrew 时可执行 `brew install uv`。仓库固定 Python 3.12 系列，补丁版本不限定。

从仓库根目录，在独立终端执行：

```bash
uv --version
cd backend
uv python install 3.12
uv sync --locked
uv run python --version
uv run --locked --group local-db python -m app.dev --port 8000 --reload
```

`uv sync --locked` 创建 `backend/.venv` 并安装锁定的运行及开发依赖；无需手动激活虚拟环境。已有可用 Python 3.12 时可跳过 `uv python install 3.12`。上面的开发启动命令还会安装 `local-db` 依赖组中的 PostgreSQL 程序，自动初始化数据库、启动数据库、执行 Alembic 升级，然后启动 API；无需 Docker、管理员权限或手填 `DATABASE_URL`。首次安装依赖、数据库程序或 Python 需要访问下载源。详情见[本地数据库自动准备](#本地数据库自动准备)。

服务监听 `http://127.0.0.1:8000`；8000 被占用或出现 Windows `WinError 10013` 时可将命令的 `--port 8000` 改为 `--port 18000`，并同步前端 `VITE_API_BASE_URL`。启动后保持此终端运行，按 Ctrl+C 停止 API 和本次使用的本地数据库进程，数据继续保留。在另一个终端验证：

```bash
curl -i http://127.0.0.1:8000/test/hello
```

预期为 HTTP 200、`Content-Type: application/json` 和 `{"message":"hello world"}`。`curl` 成功只验证接口；浏览器联调还需符合下节 CORS 配置。

以下检查均在 backend/ 执行：

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv lock --check
```

已安装依赖且不需要改动依赖时，也可直接使用虚拟环境运行检查：Windows PowerShell 执行 `.venv\Scripts\python.exe -m pytest`、`.venv\Scripts\ruff.exe check .` 和 `.venv\Scripts\ruff.exe format --check .`；macOS/Linux 对应执行 `.venv/bin/python -m pytest`、`.venv/bin/ruff check .` 和 `.venv/bin/ruff format --check .`。这样即使 `uv` 未加入 PATH，也能复用已准备好的环境。

测试默认把临时数据库放在 `backend/.pytest_cache/tmp/` 下，每次运行使用独立子目录，避免 Windows 全局 `Temp/pytest-of-<用户名>` 的权限问题及并行运行互相清理。该目录已被 Git 忽略，测试产物会保留在对应子目录中供排查。显式传入 `--basetemp` 或设置 `PYTEST_DEBUG_TEMPROOT` 时沿用调用方的配置。

测试覆盖账号验证码、注册登录、修改密码、忘记密码重置、会话撤销与有效期、Agent 账户鉴权、归属、用户额度、流式撤销、上游异常终态（无 `[DONE]` 的 EOF、长度截断等）与 `client_request_id` 幂等重放/原地重试、hello、CORS、健康检查、开发启动，以及信息系统的迁移和数据行为。默认测试使用独立 SQLite，不启动 PostgreSQL；另检查 PostgreSQL 离线迁移 SQL。可用 `uv run --locked --group local-db pytest --local-postgres` 验证真实本地 PostgreSQL 的迁移、写入、重启保留与进程停止。账号 SMTP 使用测试替身；真实 SMTP 投递需在目标环境配置并单独验收。

改密专项运行 `uv run pytest tests/test_accounts.py tests/test_password_change.py tests/test_agent_auth.py`，覆盖权限、旧/新密码、失败回滚、业务历史保留和 Agent 流撤销。加 `--local-postgres` 并安装 `local-db` 组可验证同/不同会话并发改密及登录与改密的串行化；默认跳过这三项真实锁测试，不把 SQLite 结果作为 PostgreSQL 并发证据。行为契约见[修改密码 API](app/api/accounts/API.md#post-authpassword修改密码)，浏览器步骤见[个人页](../frontend/src/pages/more/README.md#修改密码验收)。

忘记密码专项运行 `uv run pytest tests/test_password_reset.py`，覆盖泛化响应、投递失败时作废验证码、注册与重置验证码用途隔离、尝试次数上限、全部会话撤销、业务历史保留和请求字段校验；安装 local-db 组并加 `--local-postgres` 可验证同一验证码并发重置最多一次成功，以及并发申请的冷却和窗口限额。迁移 `0017_email_code_purpose` 为 `email_verification_codes` 增加 `purpose` 列并按用途建立索引，本地开发入口自动升级；已有验证码默认视为注册用途，降级会移除该列与索引。契约见[忘记密码 API](app/api/accounts/API.md#post-authpassword-resetcodes忘记密码验证码)，页面步骤见[前端账户认证](../frontend/src/api/README.md#账户认证)。

进程停止检查捕获运行中的 PostgreSQL 进程对象，在退出数据库上下文后最多等待 10 秒，确认进程退出且 `postmaster.pid` 已清除；避免 `pg_ctl` 返回与操作系统回收进程之间的短暂时差造成偶发失败。超时仍使测试失败，不通过跳过停止检查或自动重试整个测试掩盖进程残留。

## 认证限流配置与排错

登录和修改密码启用数据库共享准入及失败冷却；规则、状态码和验证码边界以[账户契约](app/api/accounts/API.md#登录失败与认证准入保护)为准。阈值固定在 `app/services/accounts/throttle.py`，本期没有新增密钥、依赖或可关闭保护的环境开关；修改阈值需同步契约和测试。来源窗口计入成功及测试入口，共享校园出口可能共同触发来源限制，客户端显示等待时间，不能靠清理账号状态绕过。

迁移先执行 `uv run alembic upgrade head`：`0018_merge_account_profile` 合流头像与密码重置分支，`0019_auth_attempts` 建立限流桶。独立数据库必须在启动新API前升级；本地开发入口自动升级。降级0019会清除限流历史，需协调停止新API；不能作为日常解除冷却的操作。

代理后运行时只信任已知入口。当前后端监听127.0.0.1，公网Nginx经SSH隧道转发并追加真实来源，Uvicorn的默认可信代理为127.0.0.1；明确配置时使用 `--forwarded-allow-ips 127.0.0.1` 或精确的 `FORWARDED_ALLOW_IPS`，不要设为 `*`，不要直接暴露后端端口。新增代理链时核对入口地址、转发头覆盖/追加规则和受保护的后端监听，再配置可信列表。应用不能修复过度信任的服务器配置；未经信任的客户端转发头不作为来源。

429按 `Retry-After` 等待，拒绝期间重复请求不延长账号冷却；成功不清除共享来源预算。503先核对迁移及数据库可用性，不关闭保护来排错。计数键只存摘要和时间，排查不输出密码、令牌或完整请求体。旧桶随认证请求有界清理，低流量时可能保留超过24小时；需要严格保留期限时由维护者安排数据库维护，不以重新注册或删除桶作为日常解锁。

隔离验证：`uv run pytest tests/test_auth_throttle.py tests/test_password_change.py tests/test_password_reset.py tests/test_migrations.py --local-postgres`，需安装local-db依赖组。并发测试仅面向临时数据库和合成账号；检查限额前置、两独立API/连接池一致、可信/非可信代理、存储失败关闭、成功恢复及两类密码流程不互相清空计数。不要对共享用户或线上入口进行压测。

## 日历与活动变更联调

合并主分支的反馈/检索合流迁移后，`0014_merge_calendar_indoor` 将其与 `0013_activity_changes` 汇成单一 head，只连接历史迁移图，不重复修改表或删除数据。从任一分支或两个 head 并存的开发库执行 `alembic upgrade head` 即可；无需手动 `stamp` 或重建数据库。

当前 `/content/calendar` 提供不依赖定位的日期窗口查询，`/content/activities/{UUID}` 提供真实详情与变更记录。新库迁移至 `0014_merge_calendar_indoor`，其中 `0013_activity_changes` 增加日期精度、状态版本和审计；本地开发入口自动升级，独立开发库执行 `uv run alembic upgrade head`。不能用旧 API/worker 绕过状态保护；有托管文章或变更时不能直接降级，需恢复兼容备份。

[信息系统的状态规则和维护入口](app/services/content/README.md#活动变更与有效版本109)说明自动处理、歧义重试、显式 CLI 更正及容量限制；[内容契约](app/api/content_feed/API.md)说明日历/详情，[前端联调](../frontend/README.md#日历真实活动联调)维护页面回归。执行 `uv run pytest tests/test_calendar_changes.py tests/test_activity_splitting.py tests/test_favorites.py tests/test_migrations.py`；真实模型、PostgreSQL、浏览器和 Android 分别记录结果，不把替身测试等同于模型效果。

## 个性化推荐与本地提醒

文章分类/收藏扩展需升级 `0016_article_feed`：新增独立 `article_favorites` 与文章—任务关联表，并复用已有分类回填关联，不修改账号兴趣或活动收藏。开发入口自动迁移，独立库执行 `uv run alembic upgrade head`。沿用下文 `app.services.recommendations.worker`、现有 `AGENT_LLM_*` 与内容处理额度，不增加独立模型密钥或第二个 worker。共享环境是否启用仍以部署入口为准。降级会删除新增文章收藏和任务关联，无法恢复收藏，操作前备份；不会删除已有分类结果。规则见[文章处理](app/services/content/README.md#文章分类结果与更新)，契约见[文章收藏](app/api/favorites/ARTICLES.md)。

专项：`uv run pytest tests/test_article_feed.py tests/test_content_feed.py tests/test_migrations.py`；安装 `local-db` 组并加 `--local-postgres` 可在隔离 PostgreSQL 检查新迁移、处理中读取、更新重处理和收藏隔离。固定合成样本的真实模型分类、网页与 Android 结果需在 PR 分别记录。

升级 `0015_personalization` 后持久保存账号偏好、公开内容分类及应用内通知；现有账号保留资料/兴趣并标记已完成引导，新账号可完成或跳过。用户注销清理偏好和通知，公开分类不包含用户数据。契约见[偏好](app/api/preferences/API.md)、[推荐](app/api/recommendations/API.md)、[通知](app/api/notifications/API.md)。前后端需配套更新，Android 需要重新同步和打包。

API 读取不调用模型。按既有方法配置 `DATABASE_URL` 和 `AGENT_LLM_*`，在独立终端运行：

```powershell
uv run python -m app.services.recommendations.worker --once
# 持续运行；共享环境启用方法见部署入口，本地运行不代表线上已部署。
uv run python -m app.services.recommendations.worker --interval 60 --limit 20
```

worker复用 #101 持久任务、模型传输、共享额度和执行租约，公开原文仅用于固定兴趣分类与原文摘录。源内容变化自动使旧分类失效；无配置、失败或无匹配时返回明确的通用候选。暂时性错误至少间隔60秒后有限重试，永久证据错误保留诊断；`--retry-failed` 可显式重试，仍遵守尝试和额度限制。不使用用户聊天额度，不在模型请求里发送身份、兴趣或位置。

本期通知为应用内消息和 Android 本地计划，无远程推送。worker更新账号通知，用户前台同步也会重算当前账号的计划；收藏/偏好更改、联网打开后撤销或重排设备提醒。没有通道不能在应用完全退出或离线期间即时撤销设备旧计划，具体权限、免打扰和范围见通知契约。部署至少启动一个独立worker；未启动且没有分类时，API仍可回退通用候选，但不能宣称后台分类已运行。

专项检查：`uv run pytest tests/test_personalization.py tests/test_content_processing.py tests/test_migrations.py`。真实模型与 PostgreSQL/Android 实际送达须另行记录，不把替身或编译结果当作送达验收；前端步骤见[个性化与提醒验收](../frontend/src/pages/more/README.md#个性化与提醒验收)。不建议有偏好/通知数据时直接降级，恢复兼容备份或保留向前兼容服务。

## CORS 与浏览器联调

本地服务直接接受浏览器跨域请求，来源白名单在 `app/main.py`：

- `http://localhost` 和 `http://127.0.0.1` 的 5173、8765、8766 端口；
- Android / Capacitor 原生来源 `https://localhost`。

允许 GET、POST、PUT、PATCH、DELETE、OPTIONS 和 Accept、Authorization、Content-Type 请求头，暴露 `X-Livelife-Backend-SHA` 与 `Retry-After` 响应头。版本头由测试部署网关注入，本地 Uvicorn 不自动生成；`Retry-After` 供反馈限流提示使用。Origin 的协议、主机和端口必须完全匹配；自定义前端端口或手机局域网网页需明确添加对应来源。`curl` 成功不等于浏览器 CORS 已通过。

前端地址配置和界面操作见[前端联调教程](../frontend/README.md#api-地址与联调)。公网预览通过同源网关访问 API，路由前缀、版本头和环境配对由[部署文档](../docs/deployment.md#api-地址与前端关联)维护。

## 数据库配置与健康检查

迁移 `0012_merge_feedback_retrieval` 合并反馈与检索的两个 `0011` 分支，后续由 `0014_merge_calendar_indoor` 与日历迁移合流；这两个合流迁移仅连接迁移图，不改写历史迁移、业务表或数据。已有任一分支或同时记录两个 head 的开发库继续执行 `alembic upgrade head`（自动开发入口会执行），无需重建数据库或手动 `stamp`；空库也可直接升级。生产与共享数据库仍按既有授权及备份流程操作。

### 本地数据库自动准备

在 backend 目录使用开发入口：

```powershell
# 若此前手动设置过连接串，先移除，以选择自动本地数据库。
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
uv run --locked --group local-db python -m app.dev --port 18000 --reload
```

`local-db` 依赖组固定 `pgembed==0.2.0`，由 uv 下载并校验锁文件中的平台安装包；包内带真正的 PostgreSQL 程序，不替换为 SQLite，也不安装 Windows 系统服务。普通 API 依赖不包含该组；预览部署在控制 venv 单独安装固定 pgembed，见[部署说明](../deploy/README.md#预览数据库与启动门禁)。当前安装包覆盖 Python 3.12 的 Windows x64、Linux x64/ARM64 和 macOS 15+ ARM64；其他平台使用下节的独立 PostgreSQL。安装包来源与平台列表见 [pgembed](https://pypi.org/project/pgembed/0.2.0/)。

首次启动创建独立 PostgreSQL 集群及 `livelife` 数据库，自动执行 `alembic upgrade head`；之后复用已有数据并补齐新迁移。程序位于 `.venv` 的依赖包内，数据和数据库日志位于 `backend/.local/postgres/`，均已被 Git 忽略。迁移失败会中止 API 启动并清理数据库进程，不报告虚假的就绪状态。`--reload` 只重启 API 子进程，父进程保持数据库运行。

数据库由 pgembed 选择可用地址：Windows 仅监听 `127.0.0.1` 的空闲端口，Linux/macOS 使用本地 Unix socket。此开发库使用本机 trust 认证，仅用于自己的开发数据；不要用它承载正式或共享服务。控制台打印实际 `DATABASE_URL`，如需在另一个终端运行 worker 或检查迁移，复制该值到该终端的环境变量，并保持开发入口运行；不要照抄固定的 5432 端口。开发入口只为自身及子进程设置连接串，不修改系统环境变量或 `.env` 文件。

`--data-dir <目录>` 可指定其他本地数据目录；路径相对当前终端，默认路径始终相对 backend。停止后保留该目录即可保留数据，不要把数据放进 `.venv`。正常 Ctrl+C 或 API 启动失败会关闭数据库；多个开发入口共用同一数据目录时，由最后一个使用者退出时停止数据库。强制杀死父进程可能留下数据库进程，下次启动会复用；不要在数据库运行时直接删除数据目录。需要重置时先停止所有使用它的进程，再备份或重命名该目录。

### 使用已有数据库或部署入口

`app/core/environment.py` 在配置模块初始化时自动读取本仓库 `backend/.env`，API、开发入口和 Alembic 共用该逻辑；路径按源码位置确定，不搜索启动目录或上级目录。文件不存在时无需创建，沿用进程环境；已有进程环境变量（包括空字符串）优先，文件不会覆盖部署注入的 `DATABASE_URL`。支持 UTF-8 和 Windows UTF-8 BOM，修改后重启后端，不需要额外加 `--env-file`。

首次配置可复制 [.env.example](.env.example) 为 `.env`；已有文件时只补充需要的键，不覆盖原配置。SMTP 示例键如下，填入邮件服务商提供的真实值即可：

```dotenv
SMTP_HOST=
SMTP_PORT=587
SMTP_FROM=
SMTP_USERNAME=
SMTP_PASSWORD=
```

`.env` 已被 Git 忽略，不提交真实邮箱凭证，也不要写进前端环境文件。本机 `.env` 不会自动上传到 Actions 或预览服务器；预览的 SMTP 注入仍按[部署边界](../deploy/README.md#预览数据库与启动门禁)处理。本加载器的固定路径、环境优先级、BOM 和跨目录启动/迁移行为由 `tests/test_environment.py` 验证，不发送真实邮件。

`DATABASE_URL` 是可选配置。标准入口 `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000` 不安装、启动或迁移数据库；未设置连接串时 hello 和存活检查可用，就绪检查返回 HTTP 503。开发入口发现进程环境或 `.env` 已配置非空 `DATABASE_URL` 时拒绝自动准备，提示切换标准入口，避免迁移错误目标。希望继续自动准备本地库时，不要在 `.env` 中配置外部数据库连接。

需要测试已有本地 PostgreSQL 时，在启动服务的同一终端设置 SQLAlchemy URL：

```bash
export DATABASE_URL='postgresql+psycopg://<用户名>:<密码>@127.0.0.1:5432/<开发数据库名>'
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

启动前替换占位字段，并自行准备独立开发数据库；不要提交真实凭证。服务启动时创建 Engine 和 Session 工厂，实际连接由请求触发；进程退出时释放连接池。URL 或驱动配置错误可能阻止启动，连接失败时先核对地址、端口、数据库和账号权限。

在另一个终端检查：

```bash
curl -i http://127.0.0.1:8000/health/live
curl -i http://127.0.0.1:8000/health/ready
```

存活检查不访问数据库；就绪检查执行 `SELECT 1`，仅验证连接，不验证业务表或迁移状态。响应和失败行为见[健康检查契约](app/api/health/API.md#健康检查)。新的[预览部署启动器](../deploy/README.md#预览数据库与启动门禁)在 API 启动前还执行迁移和业务表校验，发布同时要求 hello 及就绪检查通过；服务器控制程序升级与实际启用状态见[部署入口](../docs/deployment.md#当前实施状态)。

已提供 `migrations/`、Alembic 环境和信息、账户及 Agent 迁移。 `0018_merge_account_profile` 合流密码重置与头像两个 `0017` 分支，仅连接迁移历史，不重复改表；从任一分支执行 `upgrade head` 即可，无需手动 `stamp`。标准 Uvicorn 入口连接的独立数据库需要设置 `DATABASE_URL` 后，在 backend 目录手动执行 `uv run alembic upgrade head` 和 `uv run alembic current`；开发入口只对自动管理的本地库执行升级。预览部署的自动迁移仅针对其按 SHA 隔离的测试库，不迁移外部或正式库。账户降级会删除用户、验证码与会话数据，Agent 初始迁移降级会删除对话；执行前先备份并核对目标库。

账号接口还需要在后端进程环境设置 `SMTP_HOST`、`SMTP_PORT`、`SMTP_FROM`；需要认证时设置 `SMTP_USERNAME`、`SMTP_PASSWORD`。默认端口 587 使用 STARTTLS，端口 465 使用 SMTP SSL。SMTP 密码只由部署密钥配置注入，不写入仓库、前端变量或日志。共享/部署数据库须先执行 `uv run alembic upgrade head` 并检查 `uv run alembic current`，再启用账号 API；SMTP 配置不自动注入；预览数据库自动迁移的实现与服务器启用步骤见[部署说明](../deploy/README.md#预览数据库与启动门禁)。缺少 SMTP 配置时验证码发送返回 503。

### 临时内置测试账号

默认关闭空白登录，网页登录表单必须填写校园邮箱和密码。仅隔离的本地接口调试可显式设置 `AUTH_TEST_LOGIN_ENABLED=true` 后向 `/auth/login` 提交空邮箱/密码，以复用 `builtin-test@livelife.invalid`；这不适用于公开预览，也不能调用 Agent。关闭开关后旧测试账号令牌立即被账户校验拒绝。正常账号仍按验证码注册、密码登录、会话有效期和登出规则处理。

公开启动器显式设置 `AUTH_TEST_LOGIN_ENABLED=false`，不会继承控制进程中的开启值；代码合并不等于服务器启动器已更新，操作见[部署入口](../docs/deployment.md#当前实施状态)。接口契约见[账户认证](app/api/accounts/API.md#post-authlogin)。

### Agent 服务配置

Agent 默认关闭模型请求，直到提供服务端密钥。开发时在后端进程环境设置：

```powershell
$env:AGENT_SESSION_SECRET = '<至少 32 字节随机值>'
$env:AGENT_LLM_BASE_URL = 'https://api.example.com/v1'
$env:AGENT_LLM_API_KEY = '<服务端密钥>'
$env:AGENT_LLM_MODEL = '<兼容模型名>'
uv run --locked --group local-db python -m app.dev --port 18000 --reload
```

不要把这些变量写进前端 `.env` 或提交到仓库。自建兼容端点也可填写对应服务地址；有候选资料时，网关需支持 Chat Completions 的 `tools` 及流式 `tool_calls`。模型先收到问题、有限对话和公开片段，必要时再按选中的编号读取文章正文。会话、独立消息行及 token 使用统计写入 PostgreSQL；账号对话一直保留到主动删除或注销，登录有效期与历史保留分离，无需额外 Redis。

使用 GPT 推理模型时，额外设置 `AGENT_LLM_REASONING_EFFORT=high`，例如 `AGENT_LLM_BASE_URL=https://api.openai.com/v1`、`AGENT_LLM_MODEL=gpt-6.1-sol`。此时 Chat Completions 请求使用 `reasoning_effort` 和 `max_completion_tokens`，不发送 `temperature`；留空则保留普通兼容模型的 `max_tokens` 与温度参数。可选值为 `none/minimal/low/medium/high/xhigh/max`，具体支持范围以所选模型为准。输出上限包含隐藏推理 token，建议本测试配置使用 `AGENT_LLM_MAX_OUTPUT_TOKENS=4096`、`AGENT_LLM_TIMEOUT_SECONDS=180`。模型返回的 completion 用量包含推理消耗，一并计入用户额度。LiLi 给 `gpt-6.1-sol` 同时配置推理强度和全文补读工具时，首轮请求同一服务的 [Responses 接口](https://developers.openai.com/api/docs/guides/function-calling)，沿用配置的推理强度并设置 `store=false`。补读后的回答走 Chat Completions。官方参数见 [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)。

课程机的密钥、代理和固定版本启用方式见[测试模型配置](../deploy/README.md#测试模型配置)。

限制项及默认值：`AGENT_LLM_TIMEOUT_SECONDS=60`、`AGENT_LLM_MAX_OUTPUT_TOKENS=1024`、`AGENT_MAX_MESSAGE_CHARS=4000`、`AGENT_MAX_CONTEXT_CHARS=24000`、`AGENT_RATE_REQUESTS_PER_WINDOW=5`、`AGENT_IP_REQUESTS_PER_HOUR=30`、`AGENT_DAILY_TOKEN_QUOTA=100000`。每个用户最多一个活跃模型请求，创建或关闭对话不会重置额度。频率和 token 窗口按 UTC 计；token 用量优先使用模型返回值，缺失时按字符数估算。每日额度按已认证用户计（跨会话共用），不代表供应商结算账单。

数据库迁移由本地开发入口自动执行。独立数据库先设置 `DATABASE_URL`，再运行 `uv run alembic upgrade head`。`0005_agent_account_auth` 增加所有者与用户额度表；`0006_agent_history` 建立长期会话与消息表，并按开发阶段规则一次性清除升级前的全部 Agent 对话，账户和额度保留，在途预留保守结算。升级前结束在途请求；重复启动/升级不会清除新历史。降级也不能恢复被清理的对话，回退此版本会删除新历史。前后端须配套升级，迁移和回退限制见[Agent 迁移契约](app/api/agent/API.md#登录失效与迁移)。Agent 契约、SSE 事件和错误码见[Agent API](app/api/agent/API.md)。限流 IP 使用 Uvicorn 仅对可信代理解析后的 `request.client.host`；部署代理变化时先核对可信代理配置，不在应用层直接采信 `X-Forwarded-For`。

## 目录职责与请求处理

- `app/main.py`：创建应用、生命周期和 CORS；`app/api/router.py`：统一注册各业务模块 router（accounts、agent、content_feed、favorites、feedback、preferences、profile、recommendations、notifications、locations、health、demo）。
- `app/dev.py`、`app/db/local.py`：本地开发启动入口、专属 PostgreSQL 生命周期和自动迁移；预览受信启动器准备测试库后仍运行 `app.main:app`。
- `app/api/`：按模块组织路由包（`accounts/` 账户与认证、`agent/` 长期多会话对话、`content_feed/` 公开文章与活动、`favorites/` 活动与文章收藏、`feedback/`、`preferences/`、`profile/`、`recommendations/`、`notifications/`、`locations/`、`health/`、`demo/`），模块 `API.md` 维护契约；`app/schemas/`：Pydantic 请求与响应模型。
- `app/core/`：配置；`app/db/`：Engine、Session 工厂、UTC 时间类型及请求依赖；`app/db/models/`：共享 ORM Base 与信息模型。
- `app/services/`：按业务域组织服务用例（accounts、agent、content、favorites、feedback、ingestion、locations、notifications、preferences、reactions、recommendations、retrieval；其中 `reactions/` 仅有职责说明，尚无路由）；`app/repositories/sql/`：集中信息查询与原子写入。
- `alembic.ini`、`migrations/`：迁移配置、环境与版本脚本，导入完整模型 metadata。
- `tests/`：账号与会话、接口、CORS、健康检查、信息服务和迁移测试。

当前已实现的路由模块与对应 `API.md` 如下（`demo` 是代码模块名，对外路径仍为 `/test/hello`）；各模块契约以 [API 入口](../docs/api.md) 的索引为准：

```text
app/api/
├── router.py             # 汇总注册各模块 router
├── accounts/             # 校园邮箱注册、登录、改密、重置、注销与会话
├── agent/                # 账户所属长期会话、对话与额度
├── content_feed/         # 公开文章、活动详情、日历窗口
├── demo/                 # hello 连通性检查
├── favorites/            # 活动收藏与文章收藏（articles.py）
├── feedback/             # 反馈提交、回执、本人历史与进度
├── health/               # 存活与数据库就绪检查
├── locations/            # 地点与附近活动查询
├── notifications/        # 应用内通知与本地提醒计划
├── preferences/          # 兴趣、身份、数据使用与提醒偏好
├── profile/              # 兴趣标签目录与当前用户资料
└── recommendations/      # 公开内容候选与原文兴趣分类
```

Agent 路由位于 `app/api/agent/`，会话和模型服务位于 `app/services/agent/`；对话历史、引用快照、每日额度与 IP 限额表通过 Alembic 管理。

公开信息检索的模型配置、独立服务启动、索引 worker、重建和故障降级见[检索模块](app/services/retrieval/README.md)。默认使用覆盖全库的关键词检索，配置 `RETRIEVAL_MODE=hybrid` 后合并向量候选。迁移 `0009_hybrid_retrieval` 要求 PostgreSQL 可用的 pgvector 扩展及启用权限，即使暂未启用模型也应先检查迁移前提；模型与 worker 的实际启用范围与证据见[部署入口](../docs/deployment.md#当前实施状态)。

需要数据库的路由通过 `app/db/dependencies.py` 的 `get_session` 获取 Session；未配置时返回 HTTP 503。依赖在请求结束时关闭 Session，不负责提交事务。后续业务用例显式接收 Session，并负责提交或回滚；repository 只执行数据操作，不提交事务。

### 服务职责

各业务服务包按模块契约实现；[信息系统内部契约](app/services/content/README.md)见 `content/` 与 `ingestion/`，`reactions/` 目前只有职责说明（无表与路由）。跨模块产品规则以[架构说明](../docs/architecture.md#模块边界)和模块契约为准。

| 服务包 | 职责方向 |
| --- | --- |
| `accounts/` | 账户、登录凭据校验、会话生命周期、登录限流与身份查询 |
| `preferences/` | 用户资料、兴趣标签、个性化设置及通知偏好 |
| `content/` | 通用信息保存与查询；`processing/` 提供独立模型提取候选、原文证据校验与人工确认；`posters/` 提供海报 OCR/二维码识别 |
| `locations/` | 地点查询及附近活动检索 |
| `favorites/` | 活动与文章收藏、取消收藏和列表查询 |
| `feedback/` | 反馈提交、幂等回执、本人历史与进度、维护状态流转 |
| `reactions/` | 表情表态、表情与分数映射及聚合结果（仅职责说明，未实现） |
| `agent/` | 问题处理、基于资料的回答、来源引用和长期历史对话 |
| `ingestion/` | 已实现信源适配协议与批次导入入口；官网三信源显式采集与公众号原文离线导入已接入，持续调度与自动发现后续（#111） |
| `recommendations/` | 按偏好筛选内容及生成可解释候选；`worker.py` 复用内容处理任务生成公开原文兴趣分类并更新应用内通知 |
| `notifications/` | 应用内通知与 Android 本地提醒计划；本期无远程系统推送 |
| `retrieval/` | 关键词与可选 pgvector 混合检索、索引构建与故障降级 |

新增业务先按[契约协作流程](../docs/api.md#接口契约协作)确认接口，再创建 `app/api/<模块>/` 路由包及同目录的 `API.md`，按需要添加 schema、服务用例、repository 与模型。现有空业务路由文件尚未注册，不提供对应 API。各模块契约从公共入口链接，组织方法见[接口指南](../docs/api.md#模块契约怎么组织)。推荐分类与应用内通知、检索索引等独立 worker 已提供（见[个性化推荐与本地提醒](#个性化推荐与本地提醒)与[检索模块](app/services/retrieval/README.md)），复用服务与数据访问层，不在请求内执行长时间任务。

## 账号活动收藏联调

先升级至 `0006_activity_favorites`（自动本地开发入口会执行），通过信息系统导入真实活动，再用账户 Bearer 令牌收藏该信息 UUID。读取、取消、分页、最小快照及时间分类的主要契约见[收藏 API](app/api/favorites/API.md)。旧前端演示收藏不迁移；注销清除个人收藏，清理原始信息则保留不可用识别快照。迁移降级会丢失全部收藏，不影响账号和原活动。收藏与 Agent 迁移通过 `0008_merge_history_favorites` 合流，独立数据库执行 `alembic upgrade head`，无需改写已应用迁移。

在 backend 执行 `uv run pytest tests/test_favorites.py`；增加 `--local-postgres` 并安装 local-db 依赖组可检查真实 PostgreSQL 并发幂等与清理。前端操作步骤见[个人页收藏](../frontend/src/pages/more/README.md#账号活动收藏)。无需新增环境变量、模型服务或 SMTP 调用，测试使用独立账号和数据库。

## 用户反馈维护

用户端在“我的 → 帮助与反馈”通过 [`POST /feedback`](app/api/feedback/API.md)提交真实反馈，获得编号，并通过本人列表/详情查询公开进度。新迁移 `0011_user_feedback` 新建 `user_feedback` 与 `feedback_events`，本地自动数据库入口沿用自动升级；独立数据库先配置 `DATABASE_URL` 并执行 `uv run alembic upgrade head`。无需新增依赖、SMTP 或模型配置。降级会删除全部反馈和处理记录，不能靠重新升级恢复，操作前核对目标并备份。

**首期维护入口仅为服务器命令行，没有管理网页、管理员角色或管理 HTTP API，也不自动通知用户处理结果。** 提 PR 时需明确标注这一现状，后续便利维护入口另行开发。仅可信、持有目标数据库权限的维护者执行命令；`--actor` 记录维护者标识，用于审计，不是身份认证。不要将数据库访问权限或此命令包装成普通用户可调用的公网接口。

在 backend 目录、已配置正确数据库的服务器环境执行（本地自动库需在另一终端复制启动器打印的 `DATABASE_URL` 并保持启动器运行）：

```bash
uv run --locked python -m app.services.feedback list --status pending --limit 20
uv run --locked python -m app.services.feedback list --user-id <账户UUID> --since 2026-11-18T00:00:00+08:00
uv run --locked python -m app.services.feedback show <反馈UUID>
uv run --locked python -m app.services.feedback set-status <反馈UUID> processing --version 1 --actor '<维护者标识>' --reason '正在复现问题'
uv run --locked python -m app.services.feedback show <反馈UUID>
uv run --locked python -m app.services.feedback set-status <反馈UUID> resolved --version 2 --actor '<维护者标识>' --reason '已在对应版本验证修复' --public-note '问题已修复，请更新应用后重试'
```

`list` 按提交时间、编号倒序，默认 20 条、上限 100，支持 `--offset`、`--before`（不含该时刻）与 `--since`（含该时刻），时间必须带时区；只输出编号、账户 UUID、时间、状态、版本，不输出邮箱和正文。`show` 才输出正文与处理记录。输出为 JSON，会转义不可信内容中的控制字符及非 ASCII 字符，避免终端控制序列执行；可在安全的 JSON 查看器中查看中文，不要用 shell 执行输出。

状态为 `pending / processing / resolved / closed`；允许重新打开已关闭条目，须说明原因。`set-status` 必须带 `show` 看到的最新版本、非空操作人（至多 100 字）和原因（至多 1000 字）。版本落后会拒绝，重新查看后再操作；相同状态不新增记录。状态与审计在同一事务提交，不改写旧处理记录。内容纠错、下架和信息修改不属于此入口。

反馈及处理记录一直保留到用户注销，注销事务中全部删除；退出登录不会清除。备份生命周期由部署环境管理，应用删除不等于已清理外部备份。新分支的公开数据快照默认不复制这两张私人表的数据；同分支完整迁移与现有备份沿用部署约定。

公开进度字段与内部备注必须分开：只有 `--public-note` 明确填写的文本才对本人可见，不把 `--reason` 或 `--actor` 粘贴为公开说明。状态变化且未提供新说明会清空旧说明；只改说明时重复指定当前状态，仍须使用最新版本及内部审计原因。`--public-note=` 可显式清空；相同状态/说明不重复记审计。用户不读完整处理记录，维护CLI继续保留内部详情；#123后续复用同一服务。旧资料升级 `0020_feedback_history` 后公开说明和更新时间为null，不从历史内部备注回填；降级会丢失新增公开字段，旧正文和审计仍保留。

验证命令：`uv run pytest tests/test_feedback.py tests/test_feedback_history.py tests/test_migrations.py`；安装 local-db 组后加 `--local-postgres`，在独立临时 PostgreSQL 检查并发重试、账户限流及处理版本冲突。前端失败、重试与账号切换步骤见[反馈页面验收](../frontend/src/pages/more/README.md#用户反馈提交与验收)。浏览器替身、真实数据库联调、Android 和目标服务器部署需分别记录实际结果。

## Agent 长期历史联调

先运行迁移，再启动配对的前后端，使用独立的校园测试账号：进入 Agent 创建甲、乙会话，分别发送不同问题；从历史抽屉切换、查找、加载较早消息和删除。刷新、退出再登录、另一浏览器登录后，应能重新列出并继续本账号会话；另一账号看不到它们，切换账号不得出现旧草稿、旧消息或迟到的回答。生成中的会话删除返回提示，等待终态再重试。删除或注销后消息与引用清除，额度不因删会话返还。

专项测试：`uv run pytest tests/test_agent.py tests/test_agent_auth.py tests/test_agent_history.py tests/test_migrations.py`；`uv run --locked --group local-db pytest tests/test_agent_history.py --local-postgres` 在独立临时 PostgreSQL 验证新表、分页与历史检索。测试使用合成账号和模型替身，不需要真实模型凭据。检索的固定中文合成查询、关键词基线与 Recall@8 对照方法见[检索评测](evaluation/README.md)。完整联调真实模型、跨设备及 Android 输入法需另记验收结果。接口、上下文预算和位置隐私以 [Agent API](app/api/agent/API.md) 为准。

Agent 会话置顶需升级至 `0007_agent_pins`：只添加默认未置顶字段，保留会话与消息；降级只丢失置顶状态。临时新对话和置顶排序/接口见[Agent 契约](app/api/agent/API.md#临时新对话与置顶)。

## 系统内部信息处理

多活动使用[自动拆分与重处理流程](app/services/content/README.md#单篇文章的多活动拆分与自动重处理108)：Agent 判断数量、身份匹配和增改移除，程序校验后自动整篇事务发布，**不需要人工审批或 publish 命令**。入口为 `python -m app.services.content.splitting submit/run/show/retry/list`。官网采集使用 `--write --agent`，直接读取文章容器原文，不预选第一场活动字段。原 #101 单活动人工流程仍兼容保留。

升级 `0012_article_activities` 后，文章和活动有独立身份及证据关联，旧单活动 UUID 在成功接管时保留。地图/日历继续消费同 UUID 投影；无时间或线上无地图地点的活动可通过[公开活动列表/详情](app/api/content_feed/API.md#活动列表与详情)读取，前端入口及返回规则见[统一详情](../frontend/src/pages/detail/README.md)。独立库先 `uv run --locked alembic upgrade head`，模型与预算沿用已有服务端配置，无新依赖；pgvector 前提按检索说明准备。已托管文章不能直接回滚旧 API/worker，有数据时在线降级拒绝，需停写并恢复拆分前备份或使用兼容版本。

专项检查 `uv run --locked pytest tests/test_activity_splitting.py tests/test_official_events.py tests/test_content_processing.py tests/test_migrations.py tests/test_merge_migrations.py`；加 `--local-postgres` 检查隔离 PostgreSQL 的并发重放。[真实模型验收](evaluation/README.md#活动拆分真实模型验收)使用固定合成文章和独立数据库，配置 `AGENT_LLM_*` 后核对数量、证据、归属与版本更新，不能把替身结果作为真实模型效果。多活动默认输出预算及覆盖规则见[处理配置](app/services/content/README.md#操作与验证)。

已提供 #101 的显式原文导入、模型提取、失败筛选/诊断、显式重试、有界批量执行、缺失/冲突区分、可追溯人工回退和人工确认新增命令。它与用户聊天会话和额度隔离，复用服务端模型连接配置，不自动抓取或调度。内部契约、`CONTENT_PROCESSING_*` 配置、开发库迁移、冷启动 JSON 和重试步骤集中在[信息处理说明](app/services/content/README.md#内部-agent-信息处理101)。真实模型效果及目标环境启用情况以实际验证记录为准。
