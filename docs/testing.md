# 测试与验收入口

## 三个层次

| 层次 | 验证内容 | 位置 |
|---|---|---|
| 开发者自测 | 单项行为、错误处理和基本检查 | 本地或分支预览 |
| PR 验证 | 本次改动符合任务、不会引入明显回归 | Actions、队友本地或预览 |
| 整体联调 | 多项改动组合及阶段目标 | main 对应共享测试服 |

自动检查通过、PR 评审通过、Issue 验收通过分别提供不同证据。构建成功不能证明业务正确，网页通过不能证明手机原生能力可用。

作者和评审者可以本地运行，也可以从 PR 自动评论使用网页/API 预览或 Android 下载页。入口及启用证据统一见[部署说明](deployment.md#当前实施状态)；先核对真实检查和产物版本，再按任务验收。

## 发 PR 前操作

1. 逐项阅读 Issue 验收条件，确认依赖和接口版本。
2. 启动本地环境，或按 [部署教程](deployment.md#合并前的分支预览) 推送分支并部署预览。
3. 执行工程中实际提供的格式、类型、相关测试和构建命令。前后端命令与运行条件分别见[前端 README](../frontend/README.md#构建预览与检查)和[后端 README](../backend/README.md#后端安装启动与检查)。
4. 手动验证成功、空数据、错误及权限相关情形。
5. 查看 git diff，确认没有秘密或无关文件，更新接口和使用文档。
6. 主分支变化后同步并验证受影响部分，记录测试提交。
7. PR 中填写执行命令、手动测试步骤、结果和未测内容；有预览环境时提供链接和版本。接口改动可附调用示例，排查问题时可附日志摘要。前端 PR 无需提交界面截图或录屏。

## 队友如何验证未合并 PR

### 本地拉取

在无待处理改动的工作区，先 fetch，再创建自己的评审分支。例如 PR 的来源为同仓库 12-subscription-api：

```bash
git fetch origin
git switch -c review-12 origin/12-subscription-api
```

按工程启动文档运行，按 PR 步骤验证。若已有同名本地分支，使用另一个名称，不覆盖已有工作。跨仓库 PR 可使用 GitHub CLI 的 `gh pr checkout <编号>`，前提是已安装并认证。评审完成切回原分支；不要顺手修改作者分支并推送。

### 预览链接与测试包

打开 PR 自动评论或 Preview environments 的 Summary，查看发布状态、SHA、配对后端及有效期。没有最新可用产物时，使用上面的本地拉取方法。

打开 PR/分支提供的预览 URL，确认页面显示或部署记录标识的提交 SHA；否则可能测试了旧版本。前端接共享后端时检查接口兼容性；接口一起变更时使用配套后端。

Actions 的 Artifacts 保存日志及版本/校验记录，Android APK 从独立下载页分发，见[Android 操作](../frontend/android/README.md#3-pr-的自动测试包)。iOS 工程及分发渠道尚未提供。

## 首阶段 Demo 验收

以下是首阶段验收清单，具体完成情况由对应 Issue/PR 记录。此阶段仅 hello 接口真实联调，业务演示使用前端样例数据，不适用下节完整 MVP 的登录、订阅持久化及共享测试服要求。

### 网页与接口

- 按正式工程文档安装和启动客户端、后端，记录提交 SHA、运行环境和实际地址；不能用 design 原型运行成功代替正式工程验证。
- 样例引导、地图、详情、日历和其他页面能按 README 动线跳转，演示数据和未实现操作有清楚说明。
- `GET /test/hello` 返回 HTTP 200、JSON `{"message":"hello world"}`；前端通过真实请求展示 message。
- 验证加载状态、后端不可达、非 200 和错误响应格式的提示及重试，不用 Mock 成功掩盖联调失败。
- 在网页验证地图拖动、缩放、建筑选择、二维/三维切换和详情返回；从非地图页首次进入应用时检查位置授权，允许后修改浏览器模拟坐标并进入地图，确认蓝点/精度圈使用最新位置且首次居中；停留在地图时再次修改坐标，确认蓝点与朝向标记更新而相机不被抢占，点击定位按钮才重新居中。对 3D 再模拟精度蓝圈与楼体相交的位置，确认所有相交建筑半透明、屋顶仍弱可辨、外立面近乎透明且蓝点和朝向标可见；把蓝圈移开后外观恢复。另验证拒绝、关闭定位服务/超时和校外位置提示。楼层和活动仍不被误认作真实信息。三维不能正常运行的设备可切换二维入口，仍记录三维问题。

### 最小 Android 验证包

使用同一提交构建的 APK，在真机验证启动、资源、地图、详情、返回键、安全区、键盘及 hello 成功/失败。安装操作见[Android 工程](../frontend/android/README.md)，版本及结果按下文[真机验收记录](#真机验收记录)填写；首阶段不要求定位、推送、真实登录或商店发布。

### 复现记录

另一名成员按文档复现网页 Demo；Android 验证任务另提供真机记录，条件具备时由另一名成员复现安装和操作。记录日期、前后端 SHA、安装包标识、实际命令、网络配置、演示数据来源、步骤、结果及未测项。运行命令见模块 README，包入口见本教程。只为实际执行的项目填写“已通过”，保留未测项。

## MVP 验收清单

以下适用于后续完整业务阶段，不是首阶段 hello Demo 的验收范围。

### 兴趣订阅

- 首次进入、已有订阅、修改和重复保存行为符合约定。
- 保存后重新查询一致，错误时不显示伪成功。
- 未登录被拒绝，不可修改其他用户数据。
- 前后端字段一致，接口文档与实现一致。

### 账户与会话

- 允许的校园邮箱能够收取验证码并注册；非法域名、错误/过期验证码、重复邮箱和弱密码被拒绝。
- 邮箱密码登录、普通/记住会话有效期、刷新恢复、登出撤销和过期令牌行为符合[账号 API 契约](../backend/app/api/accounts/API.md)。
- 「注销账号」需登录密码二次确认：密码错误返回 `400` 且账号保留，成功后令牌失效、资料与验证码一并删除、原邮箱可重新注册；退出登录不等于注销。
- 「修改密码」在账户页需当前密码二次确认：旧密码错误返回 `400` 且会话保留，新密码过短、过长、与当前密码相同或携带账户选择字段返回 `422`；过期/撤销令牌拒绝操作。成功后当前会话仍可用、其他会话返回 `401`，旧密码无法登录而新密码可以登录，资料、兴趣、收藏、对话、反馈及处理记录均保留。验证并发改密与登录、事务失败回滚，以及当前 Agent 流继续、其他令牌的活动流取消并释放额度；契约与专项命令见[改密 API](../backend/app/api/accounts/API.md#post-authpassword修改密码)。浏览器覆盖表单校验、重复提交、失败重试、提交中禁用、成功/取消/离页/换号清空输入和新旧密码登录；替身验证不能代替真实后端联调或 Android 验收。
- 「忘记密码」无需登录：请求重置验证码时，未注册邮箱与已注册邮箱走相同的投递及限流流程，正常返回 `202`，投递失败同样返回 `503`，不以响应差异泄露注册状态；未注册邮箱收到的重置码不能注册或重置账号，非校园邮箱返回 `422`。已注册邮箱收到的重置验证码与注册验证码按用途隔离，不能互相使用；错误、过期、已用或超过 5 次尝试统一返回 `400`。重置成功后该账号全部会话失效、旧密码无法登录、新密码可以登录，资料与业务历史保留；并发重复提交同一验证码最多一次成功。步骤见[重置 API](../backend/app/api/accounts/API.md#post-authpassword-reset忘记密码重置)。
- 临时空白登录：两项留空可进入同一内置测试用户，刷新后恢复、退出后令牌失效；只填一项和空白注册被拒绝，普通密码错误不回退。设置 `AUTH_TEST_LOGIN_ENABLED=false` 后空白登录被拒绝、普通登录不受影响；此测试无需 SMTP。
- 未认证请求无法读取当前用户；密码、验证码和原始会话令牌不落入数据库明文或应用日志。
- 测试使用邮件发送替身；真实 SMTP 投递及共享环境数据库迁移需在目标环境单独记录。

### 地图

- 打开地图时重新请求北京时间今天至后天未结束的活动；取得校内定位后先按最早活动时间排列有活动的建筑，在查询半径内不足五栋时由信息系统按登记点直线距离用无活动建筑补位。
- 首次取得有效定位后，2D/3D 概览以用户位置为视角中心；后续位置更新只移动蓝点，不打断手动浏览。地点原文在入库/回填时唯一解析后才展示对应活动，活动详情的来源链接正确，演示楼层与真实查询结果有明确区分。
- 无活动、后端不可用、位置过期、校外范围提示和权限拒绝有可理解提示；重试后恢复。浏览器验证不能代替 Android WebView 定位权限验证。
- 目标平台真实设备验证地图渲染、点击和导航行为；如后续接入地图 SDK，追加其验证。

### 工程和文档

- 共享测试服版本明确，前后端可连通。
- 新成员按照文档能准备环境和启动项目。
- 没有把测试数据或凭证泄漏到公开记录。
- 已知问题记录为 Issue，并说明是否阻碍 MVP 交付。

推送若纳入版本范围，额外验证授权/拒绝、前台/后台、重复提醒、点击跳转；不同系统和厂商真机分别记录。模拟发送成功不能保证系统通知送达。

## 共享测试服约定

- main 合并后的部署成功才更新环境版本标识；失败记录真实状态。
- 测试账号、测试数据与正式环境隔离，使用模拟通知或受控设备，避免真实群发。
- 数据重置提前告知正在联调的成员，记录重置方法和负责人。
- 分支预览不覆盖共享测试服。预览中的数据库迁移也不能操作正式数据库。
- 测试报告记录提交 SHA、地址、设备/系统、步骤和结果。

## 发现 Bug 和验收完成

通过 Bug 表单记录最短复现、预期/实际、环境、截图和日志摘要。日志先移除密码、令牌和私有内容。将缺陷关联到相关父 Issue/Milestone，阻塞项标记明确原因。

任务验收完成后，在 Issue 记录证据并关闭。父 Issue 只有整体流程通过才关闭。MVP 最终验收记录确定的提交 SHA，供 Tag 和 Release 使用；发布不能悄悄换成后来未测的提交。

## Android 测试包操作

安装、覆盖升级、本地调试和手动选择前后端见[Android 工程教程](../frontend/android/README.md)。构建、签名和配置维护见[分发工具](../deploy/ANDROID.md)。验收先核对手机中实际安装的版本，再按以下清单操作。

main 自动补包的双向完成顺序、旧回调、并发和纯后端提交由[分发控制回归](../deploy/tests/README.md#android-稳定入口补包)覆盖。线上验收另核对下载页的客户端 SHA 和 versionCode。

### 真机验收记录

由另一名成员在 PR 评论中填写，未执行项目写“未测”，不要用网页或模拟器结果替代真机结果：

```text
设备 / Android / WebView：
测试日期：
versionCode / APK SHA-256：
客户端 SHA / 后端模式 / 加载时 SHA / 实际响应 SHA：
安装、覆盖升级：
启动、字体、图片、许可证入口：
地图 2D / 3D、拖动缩放、建筑与活动详情：
返回键关闭弹层、页面返回、顶层退出：
安全区、键盘弹出与收起：
外部署名链接由系统浏览器打开，返回后应用保留原页面：
真实 hello、断网/错误提示、过期提示：
结果及未测项：
```

发现问题附上复现步骤和版本；构建成功和 AI 自查不替代成员正式评审。

## 模块专项检查

按本次修改范围阅读对应步骤，实际命令和结果填写在 PR 中：

| 修改范围 | 检查入口 |
| --- | --- |
| Agent 长期多会话、检索、限额和 SSE | [Agent API 与配置](../backend/app/api/agent/API.md)、后端 `tests/test_agent.py`、`tests/test_agent_history.py`；前端历史恢复见 [Agent 页面回归](../frontend/src/pages/agent/README.md#多会话历史与恢复) |
| 前后端基本检查 | [前端 README](../frontend/README.md#构建预览与检查)、[后端 README](../backend/README.md#后端安装启动与检查) |
| 账号活动收藏、时间分类与恢复 | [收藏 API](../backend/app/api/favorites/API.md)；[个人页联调](../frontend/src/pages/more/README.md#账号活动收藏)，后端 `tests/test_favorites.py`、前端 `npm run test:favorites` |
| 个人资料接口、兴趣标签与账户会话鉴权 | [个人资料 API](../backend/app/api/profile/API.md)；后端 `uv run pytest tests/test_profiles.py` |
| 忘记密码与邮箱验证码重置 | [账户 API](../backend/app/api/accounts/API.md#post-authpassword-reset忘记密码重置)；后端 `uv run pytest tests/test_password_reset.py`，真实数据库并发加 `--local-postgres`；核对泛化响应、用途隔离、尝试上限、全部会话撤销、业务历史保留，并另记真实 SMTP 投递结果 |
| 信息采集接口、持久化、查询与迁移 | [信息系统验证](../backend/app/services/content/README.md#迁移验证与回滚) |
| 本地 PostgreSQL 自动准备、持久化与停止 | [后端开发入口及集成测试](../backend/README.md#本地数据库自动准备)；真实数据库测试用 `uv run --locked --group local-db pytest --local-postgres` |
| 内部工具与构建剔除 | [个人页验收](../frontend/src/pages/more/README.md#前端内部工具开关验收) |
| Android 手绘渲染 | [手绘回归](../frontend/src/plugins/README.md#android-手绘渲染回归) |
| 静态手绘资源、尺寸与导航状态 | [手绘回归](../frontend/src/plugins/README.md#android-手绘渲染回归)、[资源与旧缓存迁移](../frontend/src/assets/sketch/README.md) |
| 个人页返回键 | [页面回归](../frontend/src/pages/more/README.md#android-个人页返回回归) |
| 地图与外链 | [地图说明](../frontend/src/pages/map/README.md#外部网页与地图故障区分) |
| 日历与活动状态 | [日历页面联调](../frontend/README.md#日历真实活动联调)、[活动变更规则](../backend/app/services/content/README.md#活动变更与有效版本109)；后端 `tests/test_calendar_changes.py`，前端 `scripts/calendar.test.mjs` |
| 公开活动详情与返回 | [详情专项验收](../frontend/src/pages/detail/README.md#验证)；后端 `tests/test_activity_detail.py`，前端 `scripts/activity-detail.test.mjs`；分别记录真实后端、窄屏及 Android 结果 |
| 个性化、引导与本地提醒 | [偏好、推荐及通知验收](../frontend/src/pages/more/README.md#个性化与提醒验收)；后端 `tests/test_personalization.py`，前端 `scripts/reminders.test.mjs`；模型替身、真实模型、网页、Android 实际送达分别记录 |
| 文章分类、固定标签与文章收藏 | [兴趣广场验收](../frontend/src/pages/interests/README.md#本地验证)；后端 `tests/test_article_feed.py` 可加 `--local-postgres`，前端 `scripts/article-bookmarks.test.mjs`；核对模型证据、版本失效、分页与账号隔离 |
| 分级楼层与教室资料 | [室内资料及验证](../frontend/src/pages/map/MODELING.md#分级室内资料)；`npm run test:indoor`，历史图与实地现状、图面坐标与地理精度分别核对 |
| 用户反馈 | [前端提交与失败重试](../frontend/src/pages/more/README.md#用户反馈提交与验收)、[本人历史与进度](../frontend/src/pages/more/README.md#我的反馈历史与进度)、[后端维护与独立数据库测试](../backend/README.md#用户反馈维护)；真实联调与浏览器替身结果分别记录 |
| 前台定位平台适配 | [平台定位说明](../frontend/src/platform/README.md#前台定位)；网页分别验证允许、拒绝、关闭位置服务/超时、路由切换后的位置更新与地图手动居中；Android 粗略位置及持续监听待实机验证 |
| PR 预览打开、关闭和重开 | [生命周期控制回归](../deploy/tests/README.md#后端与网页环境回归)，合入 main 后另核对通知、控制运行和同一条 PR 评论 |
| 部署、网关、队列和 SSH | [部署工具测试](../deploy/tests/README.md) |

## 第四阶段体系化测试与真实链路 E2E

按用况图把全项目 19 个用户任务（3 类参与者 / 6 条任务链）对应到 19 个测试功能点。测试设计、覆盖与缺口见[体系化功能测试设计](testing/体系化功能测试设计.md)、[用况测试覆盖总表](testing/用况测试覆盖总表.md)、[验收条件覆盖矩阵](testing/验收条件覆盖矩阵.md)、[验收层缺口清单](testing/验收层缺口清单.md)，完整报告见[第四阶段测试分析报告](reports/测试分析报告-Livelife.docx)。

- 前端单元/替身脚本：`frontend/scripts/*.test.mjs`、`*.browser.mjs`；本轮新增 `auth-session-guards.test.mjs` 与 14 个 `e2e-*.browser.mjs` 真实链路脚本（不替换 `window.fetch`、不写合成令牌）。
- 浏览器驱动与夹具：`tests/e2e/`；CDP 驱动（`cdp-e2e-*.mjs`）、维护者采集处理链（`e2e-ingest.mjs`）、合成账号/内容/活动与本地 SMTP/模型桩（`support/`）。环境变量、准备数据与逐链运行方式见 [tests/e2e/README.md](../tests/e2e/README.md)。
- 测试只使用本地合成账号、合成样本与本地桩；运行产物（凭据、结果 JSON 等）写入 `tests/e2e/.out/`，已被忽略，不提交。
- 本轮结果（2026-12-07 起三轮，至 2026-12-16）：15 条真实链路 118 个检查点通过；7 个单点变异全部被断言/测试捕获；单元层 15/19、集成层 19/19、系统层真链路 19/19、验收层 0/19；87 条验收条件为 35 覆盖 / 42 部分 / 10 未覆盖。边界：Agent 模型端为本地兼容桩、找回密码邮件为本地 SMTP 捕获、地图定位为 CDP 覆盖、采集处理为 CLI 直导、账号与内容为合成、单环境执行。验收层仍需业务代表在真实环境用真实数据执行，不能用脚本或合成数据回填。

## 历史验证证据

多活动拆分的合成文章、Agent对账替身、身份更新、回滚及真实PostgreSQL并发检查见[信息系统验证入口](../backend/app/services/content/README.md#单篇文章的多活动拆分与自动重处理108)；固定场景和独立数据库的[真实模型验收](../backend/evaluation/README.md#活动拆分真实模型验收)另行执行。真实模型效果和未配置/未测项在PR分别记录，不由替身测试代替。

- 网页初始化及后端 hello：[PR #30](https://github.com/TomoriKaho/Livelife/pull/30)、[PR #32](https://github.com/TomoriKaho/Livelife/pull/32)。
- 内部工具开关、手绘、缓存和返回行为：[迁移前测试记录](https://github.com/TomoriKaho/Livelife/blob/fbdc35694a2aa3f84ae5dc1a2737eceee27c16e3/docs/testing.md)、[PR #45](https://github.com/TomoriKaho/Livelife/pull/45)。
- 部署与 SSH：[PR #34](https://github.com/TomoriKaho/Livelife/pull/34)、[PR #46](https://github.com/TomoriKaho/Livelife/pull/46)、[部署证据索引](deployment.md#验证记录索引)。

新测试记录写在对应 PR/Actions，不再逐次追加到本教程。另一名成员的完整复现、最新 APK 返回键及全项真机验收仍需实际记录。
