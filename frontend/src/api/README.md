# 客户端 API 调用

本目录维护请求和客户端失败处理。服务端契约从[共享 API 入口](../../../docs/api.md)及对应模块说明读取；页面交互由页面模块维护。当前真实业务请求包括 hello、账户、个人资料、Agent 对话、地图活动查询、活动收藏、用户反馈、个性化推荐与通知。

## 个性化与通知

兴趣广场的公开分类/标签字段由 `content.ts` 读取并校验，定义见 `content-processing.ts`，不逐条调用模型。`article-bookmarks.ts` 使用独立 `/favorites/articles` 与账户请求隔离机制；`article-bookmarks-core.ts` 管理确认后更新、分页、幂等重试及迟到读写，账号变化清空全部私有状态。具体范围与验收见[兴趣广场](../pages/interests/README.md)，不复用活动 ID/时间分类作为文章收藏。

偏好读取共享同一在途请求，保存期间读取等待服务端写入确认；账号变化丢弃旧请求。对应回归为 `node --test scripts/preferences.test.mjs scripts/personalization-request.test.mjs`。

[`personalization.ts`](personalization.ts) 调用账户偏好、公开/登录推荐及本人通知接口，统一校验 Android 配置和预览 SHA，十秒超时；请求发送前及响应读取后核对令牌与会话代次，拒绝迟到账号结果。401 清除当前会话，失败不回填样例。契约见[偏好](../../../backend/app/api/preferences/API.md)、[推荐](../../../backend/app/api/recommendations/API.md)和[通知](../../../backend/app/api/notifications/API.md)。偏好共享状态只采用服务端确认值；位置仅在应用定位已开启、已有授权新鲜坐标且个性化开启时随推荐读取传递，不为推荐重新启动采集。Android 本地提醒的计划校验、系统权限、重排与离线限制见[平台说明](../platform/NOTIFICATIONS.md)。

## 用户反馈

[`feedback.ts`](feedback.ts) 向 [`POST /feedback`](../../../backend/app/api/feedback/API.md) 发送登录账户 Bearer、正文及客户端请求 UUID，检查 Android 配置、预览后端 SHA 和回执编号/时间。15 秒未完成、断网、服务异常或无效回执都不能显示成功；错误提示保留草稿，使用原 UUID 重试以确认结果。429 读取 `Retry-After` 提示等待。不会自动发送设备诊断、聊天、定位或日志。

[`feedback-core.ts`](../pages/more/feedback-core.ts) 管理在途禁用、规范化正文、同正文重试 UUID 和确认后回执。编辑正文后新提交使用新 UUID；仅保存在当前表单内存中，离开帮助面板/页面或刷新会丢失草稿与未确认请求 UUID，遇到不确定结果应先留在页面重试。账号变更同步清空私有状态；请求层同时核对令牌和会话代次，旧 401 不得退出新账号，迟到回执不得覆盖新状态。会话失效也会清空草稿，避免带到另一个账号。

[`feedback-history.ts`](feedback-history.ts) 读取本人分页列表和详情，复用账号请求的配置、版本、超时和身份检查，校验编号/时间/状态与分页；只展示独立公开说明，不显示内部审计。`feedback-history-core.ts` 按会话及请求代次隔离列表和详情，翻页失败保留前页，选择变化立即移除旧详情；账号变化清空私有内存，迟到成功和错误都不能回填。执行 `node --test scripts/feedback-history.test.mjs scripts/feedback.test.mjs` 验证这些边界。用户入口为“我的反馈”，回执可直达详情；维护入口仍为[可信服务器 CLI](../../../backend/README.md#用户反馈维护)。`npm run test:feedback` 验证重试与身份隔离状态，浏览器替身及真实联调步骤见[个人页说明](../pages/more/README.md#用户反馈提交与验收)。

## 地图与日历活动查询

[`map-activities.ts`](map-activities.ts) 读取地图 [`GET /locations/activities`](../../../backend/app/api/locations/API.md)，保留位置及明确时刻门槛，排除取消和延期未定。日历使用 [`activities.ts`](activities.ts) 读取公开 [`GET /content/calendar`](../../../backend/app/api/content_feed/API.md)，以北京时间日期窗口查询，不要求定位或地点解析。仅日期、全天、跨日、缺结束、线上和地点未知均按契约展示；未知日期/延期未定单独读取。日历请求携带 `summary=true`，打开详情时再取完整内容。每页独立计时 15 秒，遇到超时、网络中断、响应正文解析失败或 HTTP 408/502/503/504 时自动重读该页一次。切换日期范围会取消旧请求。分页持续至 next_offset=null，按 ID 去重；超过100页明确报错，不把部分结果当完整结果。

两个请求模块均检查 Android 配置与预览后端 SHA。日历 hook 取消旧窗口请求、拒绝迟到结果、十秒超时，加载/空/错误及重试分开，失败不回填样例。信源按钮对完整结果显示筛选；路由 query 保留月/周、所选日、月份、来源及时间待定模式，详情返回时恢复。详情公开读取 `/content/activities/{UUID}`，十五秒超时；不存在/不可用与读取失败分别提示，不使用演示内容和评论。只渲染纯文本，原文链接只允许 HTTP(S)。收藏复用账户统一状态，匿名浏览不受影响。

界面与专项验证见[日历联调](../../README.md#日历真实活动联调)。

## hello 调用与失败处理

[hello.ts](hello.ts) 的 `fetchHello` 发起 `GET /test/hello`，API 基地址由平台适配提供。开发环境变量与联调步骤见[前端 README](../../README.md#api-地址与联调)，内部工具界面见[个人页说明](../pages/more/README.md#演示边界与验证)。

- 请求使用 `Accept: application/json`，客户端 10 秒未完成时中止。
- 仅 HTTP 200 且 JSON 对象中的 `message` 为字符串 `hello world` 时返回成功。
- 网络不可达、超时、非 200、无效 JSON 或字段不符返回可显示的失败原因，页面可重试。加载、按钮禁用和提示文案由调用页面维护。
- 网页预览或 Android 分发配置启用时，核对真实响应的 `X-Livelife-Backend-SHA`；own/fixed 必须与配置 SHA 一致，staging 可随 main 更新。Android 调用前另核对安装包状态；配置或状态无效时停止测试，不回退 localhost。

客户端校验失败不新增服务端错误码。自动行为测试与运行条件见[前端检查](../../README.md#构建预览与检查)，真实请求及断网重试按[测试入口](../../../docs/testing.md#网页与接口)验收。

认证请求遇到429会抛出 `AuthRateLimitError`，从整数 `Retry-After` 读取等待秒数（无效头回退60秒，最多900秒），保留现有会话。登录表单显示按截止时间计算的倒计时并暂时禁止再次提交，切到找回密码仍可使用，返回登录不会清零倒计时；刷新页面不解除服务端限制。修改密码显示同一等待提示。规则与来源配置见[账户契约](../../../backend/app/api/accounts/API.md#登录失败与认证准入保护)。执行 `node --test scripts/auth-throttle.test.mjs` 验证响应解析、边界及会话保留；独立 Vite 引导页可执行 `await (await import('/scripts/auth-throttle.browser.mjs')).verifyLoginCooldown()` 验证倒计时、重复提交、找回入口和模式切换，使用合成输入及替身429。真实服务/浏览器/Android结果需分别记录。

## 个人资料请求

[profile.ts](profile.ts) 维护 `/profile/interests`、`/profile/me` 的读取与更新，服务端契约见[个人资料 API](../../../backend/app/api/profile/API.md)。

- 令牌由[账户认证](#账户认证)统一读取。勾选“记住登录”时写入 `localStorage`，否则写入 `sessionStorage`。没有令牌时跳过资料请求，页面显示未登录引导。
- 请求沿用 10 秒超时。当前会话的 `401` 由请求层调用账户模块的 `clearSession()` 清除本地令牌与当前用户，页面回到未登录状态；旧会话响应不影响新账号；`503` 提示数据库未配置，`400`/`422` 提示内容不符合要求，其它状态与网络异常返回可显示原因。
个人资料新增 `avatar_id`，取值与[后端资料契约](../../../backend/app/api/profile/API.md#内置头像与兼容性)一致。`state/profile-editor.ts` 统一已确认资料与草稿、默认头像、提交锁和读取/会话代次；新客户端提交头像后必须收到对应确认值，否则保留草稿并提示失败。未传头像的旧客户端保持兼容。页面与专项回归见[个人资料头像验收](../pages/more/README.md#个人资料头像与保存验收)。

- `PATCH` 只提交出现的字段，兴趣整体替换；保存成功后用响应回填昵称、简介和兴趣顺序。
- 请求前核对 Android 安装包状态；测试配置启用时校验响应的 `X-Livelife-Backend-SHA`，固定版本必须一致，staging 接受有效的更新 SHA。状态或版本失败不回填资料，也不把配置错误当成登录失效。独立 Vite 日历页可执行 `await (await import('/scripts/profile.browser.mjs')).verifyProfileConfiguration()` 验证版本与安装包门禁；网页替身检查不代表 Android 真机验收。

## Agent 对话

发送时仅在设备级应用定位偏好开启、共享状态已定位且坐标未过期时自动附带位置；关闭后后续提问不携带坐标，文本问答仍可使用。已发送的位置无法撤回；偏好与取消规则见[平台定位](../platform/README.md#前台定位)。

[agent.ts](agent.ts) 使用账户 Bearer 令牌认证，并以路径会话 ID 定位当前用户的长期对话；分页列出、读取、发送、反馈与删除都由服务端核对归属。`sessionStorage` 的 v3 缓存仅包含当前会话 ID，并绑定账户 ID 与 API 地址，旧 v1/v2 缓存不再恢复。登出、过期、注销、切换账号及跨标签账户变更时清除缓存并中止活动流；请求返回及 SSE 事件回填前检查身份代次，拒绝上一账号的迟到响应。账户 401 要求重新登录，不自动创建匿名会话。`agent-stream.mjs` 解析 SSE 的开始、来源、文本增量、用量、完成和错误事件；失败时保留用户问题供重试。附件不会加入请求。服务端字段和错误语义见[Agent API](../../../backend/app/api/agent/API.md)。

创建会话和开启消息流共用 HTTP 错误解析：429 在错误码之外保留可解析且带时区的 `detail.reset_at`，供页面按设备时区显示。旧响应只有错误码时沿用重试提示。

`loadAgentQuota` 通过同一身份校验读取本账号账本，不缓存响应。读取失败后，重新打开历史侧边栏或恢复联网会再次读取。服务端时间与计量语义见[本人每日额度](../../../backend/app/api/agent/API.md#本人每日额度)。

Agent 的临时新对话只保存绑定账号与 API 地址的选中提示，空历史不自动创建；首次发送才调用创建。`pinAgentSession` 调用账号所有权保护的 PATCH 保存置顶，列表统一由服务端排序，细节见[Agent 契约](../../../backend/app/api/agent/API.md#临时新对话与置顶)。

## 兴趣广场内容

[`content.ts`](content.ts) 调用公开的 [`GET /content/articles`](../../../backend/app/api/content_feed/API.md)，使用平台 API 基地址、Android 状态和预览后端 SHA 校验。响应校验拒绝不安全的外链和非法分页；不发送账号令牌。搜索、平台和完整来源名称传给服务端，分页按 ID 去重；十秒超时、取消及迟到响应由 [`useContentFeed.ts`](../pages/interests/useContentFeed.ts) 管理。空列表和网络失败不回退演示内容。原文以 HTTP(S) 链接打开，缺失字段文案及验证步骤见[页面说明](../pages/interests/README.md)。

## 新增业务请求

按已确认的模块契约实现请求和类型，复用平台地址配置；后端未完成时明确标识 Mock。接口变化同步受影响的调用方、错误处理和测试，不将部署私钥或其他服务端秘密打包进客户端。

## 账户认证

`restoreSession()` 在后台验证登录，公开页面可以先挂载。只有当前会话收到已核实来源的 `401` 才清除凭据。断网、超时、配置异常、`5xx` 或成功回执缺少有效的 `id`、`email` 时，保留凭据并允许重试。“我的”和 Agent 显示重试入口。个人页确认身份后再加载资料，空简介提示未填写。

同一令牌、同一身份代次的并发恢复共用一次 `GET /auth/me`。换号后新身份立即独立验证，旧请求不能回填用户、清除新会话或结束新验证。改密、注销账号（`DELETE /auth/me`）等受保护操作在等待前记录身份，验证失败或身份变化时不发送请求。回归步骤见[网页登录往返与会话回归](../pages/more/README.md#网页登录往返与会话回归)。

登录返回目标由纯模块 `auth-return.ts` 统一校验，只允许 `/more` 与 `profile/interests/permissions/favorites` 四种 `pane`，拒绝外链、片段、多余或重复参数。直达游客子面板时先等待当前历史条目归一为 `/more`，再进入登录；取消、网页或系统返回不会再次落入登录循环。面板恢复支持同页 query 变更，资料编辑器等待真实资料载入再初始化。保存、退出和注销后清理面板参数；失效或换号退出受保护面板并丢弃旧草稿。

[`auth.ts`](auth.ts) 调用[账户与认证 API](../../../backend/app/api/accounts/API.md)，实现校园邮箱验证码、注册、登录、会话恢复和退出。记住登录时令牌写入 `localStorage`；普通登录使用 `sessionStorage`，退出时请求服务端撤销并清理两种存储。前端仅持有 Bearer 令牌，不保存密码或邮箱验证码。通过 HTTPS 连接非本机服务；不要将令牌或其他秘密写入日志。

网页预览按配对后端隔离登录状态。连接 staging 的页面共享 staging 会话；带分支摘要的后端按分支数据库共享，同分支更新代码后仍可使用原会话；旧的纯 SHA 后端按实例隔离。首次从旧版预览升级时需要重新登录一次，因为旧存储项没有记载所属后端。

注销账号只有在服务端确认成功后才清理本地会话；密码错误、服务故障或网络失败均保留令牌和当前用户，供修改密码或重试。独立 Vite 日历测试页的 Console 可执行 `await (await import('/scripts/profile.browser.mjs')).verifyDeletionSession()`，使用虚构响应验证失败保留和成功清理；它与主动退出登录的本地清理策略不同。

`changePassword()` 调用 [`POST /auth/password`](../../../backend/app/api/accounts/API.md#post-authpassword修改密码)，只提交当前密码与新密码，前端不保存密码或哈希；成功后不更换本地令牌（当前会话保留），服务端撤销该账号其他会话。`400` 提示当前密码错误，`422` 提示新密码不合规，`401` 沿用会话失效清理。退出、失效或换号时账户页立即清空并关闭改密表单；请求回填绑定原会话代次及表单代次，迟到结果不能清空新表单或显示旧账号的成功提示。在独立 Vite 日历页执行 `await (await import('/scripts/profile.browser.mjs')).verifyPasswordSession()` 验证这些边界，使用虚构凭证和接口替身。

改密表单提交期间禁用三个输入和操作按钮，避免重复提交及编辑尚未确认的值。执行 `await (await import('/scripts/profile.browser.mjs')).verifyPasswordForm()` 验证长度、相同密码、两次确认、错误重试、重复提交以及成功/取消/离开账户页后的清空。它使用接口替身；真实后端与新旧密码登录的联调步骤见[个人页验收](../pages/more/README.md#修改密码验收)。

`sendPasswordResetCode()` 与 `resetPassword()` 调用[忘记密码接口](../../../backend/app/api/accounts/API.md#post-authpassword-resetcodes忘记密码验证码)，不需要登录：重置验证码响应保持泛化，前端提示“如果该邮箱已注册，重置验证码已发送”，不据响应判断邮箱是否存在；新密码沿用 10–128 位限制，`400` 提示验证码错误或已过期，`422` 提示新密码不合规，`503` 提示邮件服务不可用。重置成功后服务端撤销该账号全部会话，前端仅在原身份仍有效且属于重置邮箱时清理本地令牌（不能清除请求期间新登录的会话），并切回登录表单，要求用新密码重新登录。成功后不保存验证码或密码，提示语与输入随表单一起清空。

登录和注册表单均要求校园邮箱、密码；本地可选测试入口只供接口调试，且没有 Agent 权限，见[账户契约](../../../backend/app/api/accounts/API.md#post-authlogin)。

在独立本地 Vite 测试标签页执行 `await (await import('/scripts/agent-auth.browser.mjs')).verifyAgentAuth()`，验证账户/对话凭证分离、切换账号时拒绝迟到历史、清除缓存、中止 SSE、401 不匿名重试及跨标签变更。使用虚构令牌和响应，不访问真实模型。


## 地图附近活动

[`map-activities.ts`](map-activities.ts) 复用平台地址、Android 状态与后端 SHA 校验，调用标准 `GET /locations/activities`。传递设备经纬度、时间戳、半径、关键词与时间窗口；翻页固定服务端返回的时间边界，校验结构化地点、距离、活动及分页字段，按 ID 去重。十秒超时、旧请求取消、迟到响应与定位失效处理在 [`useNearbyActivities.ts`](../pages/map/useNearbyActivities.ts) 中维护。正式字段见[地图接口](../../../backend/app/api/locations/API.md)，启动步骤见[地图联调](../pages/map/README.md#本地信息系统联调)。

## 公开活动详情

公开活动详情由 [`activities.ts`](activities.ts) 匿名读取，契约、编号/响应及外链校验在 [`activity-contract.ts`](activity-contract.ts)。404 与网络、503、格式错误分开；页面请求代次、15 秒超时和离页取消见[详情模块](../pages/detail/README.md)，不因读取失败清除已确认收藏或回退样例。详情、日历、地图及收藏通过同一个活动 UUID 跳转。

在独立本地 Vite 登录页（`#/onboarding`）执行 `await (await import('/scripts/password-reset.browser.mjs')).verifyPasswordReset()`，使用虚构凭证和邮件/API 替身验证发送失败重试、冷却、确认密码、错误码重试、重复提交和返回清理。提交及发送期间禁用输入与流程切换，切换登录/注册/重置时清空密码和验证码，离页后的迟到结果不回填。真实后端网页联调需另用独立开发账号记录，不能把此脚本等同于真实 SMTP 或 Android 验收。

## 活动收藏

[`favorites.ts`](favorites.ts) 使用账户 Bearer 调用[收藏 API](../../../backend/app/api/favorites/API.md)，实现幂等 PUT/DELETE、分页、最多 100 个 ID 的批量状态及本人收藏摘要。十秒超时、响应结构/安全外链校验、Android 安装包状态和预览后端 SHA 门禁均在请求层执行；401 只在仍为原凭证时清除会话。服务端按登录态确定所有者，客户端不提交 user_id。

[`../state/favorites.ts`](../state/favorites.ts) 和 `favorites-core.ts` 管理共享内存，不在浏览器持久化收藏副本。状态查询在同一微任务中合并，分页按 ID 去重；写入成功才更新，按目标防重复提交。登出、过期和账号切换清空；身份、分类请求代次及单条写入版本防止旧响应回填。重新进入页面/回到前台重新查询服务端，其他设备的变化在重新查询后可见，不新增 WebSocket。界面、时间分类和验证步骤见[个人页收藏](../pages/more/README.md#账号活动收藏)。
