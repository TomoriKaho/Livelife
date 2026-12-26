# 前端开发

客户端使用 Vue 3、TypeScript、Vite 和 Vue Router，地图使用 Canvas 2D 与 Three.js，Android 使用 Capacitor。整体方案见[架构说明](../docs/architecture.md#技术栈与实施阶段)。

- [运行环境与安装](#运行环境与安装)
- [API 地址与联调](#api-地址与联调)
- [构建、预览与检查](#构建预览与检查)
- [内部调试工具与构建模式](#内部调试工具与构建模式)
- [手绘 UI 渲染](src/plugins/README.md)与[静态装饰资源](src/assets/sketch/README.md)
- [界面风格切换](src/pages/more/README.md#界面风格切换)：默认彩铅、设备级燕园像素与回归步骤。
- [Android 开发与测试](android/README.md)

## 运行环境与安装

使用符合 `frontend/package.json` 的 Node.js：`^20.19.0 || >=22.12.0`，并使用随 Node.js 提供的 npm。可从 [Node.js 官网](https://nodejs.org/) 安装满足范围的版本。网页检查/构建在 Ubuntu 24.04 课程机执行，固定 Node.js `24.13.0` 和 npm `11.6.2`，按 package-lock.json 安装。建议成员使用同一版本。完整行为测试会直接导入 `.ts`，还需要 Node 的原生 TypeScript 支持；满足 Vite 的 engines 范围不等于能运行全部测试。Node 24.13.0 是已验证的推荐环境，不限定为唯一补丁版本。

从仓库根目录执行：

```bash
node --version
npm --version
cd frontend
npm ci
test -f .env || cp .env.example .env
npm run dev
```

首次配置时复制环境变量样例；已有 `.env` 时保留自己的配置。开发入口为 `http://127.0.0.1:8765/`，哈希路由默认进入引导页。登录表单必须填写校园邮箱和密码；注册需邮箱验证码。登录触发限流时显示等待倒计时，找回密码仍可进入；策略与客户端排错见[认证请求说明](src/api/README.md#账户认证)。地图等公开样例页仍可直接访问，Agent 页面需要真实登录。`vite.config.ts` 使用严格端口，8765 被占用时启动失败；可停止自己的旧预览，或执行 `npm run dev -- --port 8775` 指定空闲端口。

## API 地址与联调

在 `.env` 或 `.env.local` 中设置公开配置 `VITE_API_BASE_URL`；本地默认 `http://localhost:8000`。后端的安装、监听和 CORS 见[后端 README](../backend/README.md#cors-与浏览器联调)。服务端契约见[API 文档](../docs/api.md)，客户端失败处理见[请求模块](src/api/README.md)。

Vite 在启动或构建时读取变量；修改后重启开发服务，或重新构建。变量会进入浏览器产物，只能保存公开配置。当前没有 Vite API 代理，浏览器直接请求基地址。

开发及 preview 构建的“我的 → 帮助与反馈 → 接口连通性测试”显示后端地址。点击“测试连接”发起真实 hello 请求，加载期间禁用重复点击。页面不可达先检查前端端口；页面可访问但连接失败时检查后端监听、API 地址和实际网页 Origin。自定义前端端口需同步后端 CORS 白名单。

手机中的 localhost 指向手机自身。手机浏览器的局域网 Origin 需另外配置，Android 本地同步及 HTTPS 地址配置见[Android 教程](android/README.md#2-本地运行到手机或模拟器)。

## 构建、预览与检查

以下命令均在 frontend/ 执行：

```bash
npm run build:preview
npm run preview
```

`build:preview` 先运行 `vue-tsc -b` 类型检查，再执行开启接口测试工具的 Vite preview 模式构建，产物位于 `frontend/dist/`。`preview` 提供本地构建预览 `http://127.0.0.1:8766/`；它要求先构建，不是正式生产服务器。预览端口也为严格端口，可用 `npm run preview -- --port 8776` 指定其他空闲端口。

`build`、`build:preview`、`build:production` 的额外参数直接传给 Vite，例如 `npm run build:preview -- --base=/demo/`。静态手绘产物检查通过对应的 npm `postbuild*` 钩子执行；production 钩子还检查内部工具已剔除。不要把检查脚本接到主构建命令末尾，否则 npm 会把 `--base` 等参数传给检查脚本而不是 Vite。

课程机预览资源路径可在本地复现（以下环境变量只用于本次命令）：

```bash
VITE_WEB_PREVIEW=true VITE_WEB_BUILD_ID=fe-0000000000000000000000000000000000000000-1-1 npm run build -- --base=/__livelife/web-builds/fe-0000000000000000000000000000000000000000-1-1/
VITE_WEB_BUILD_ID=fe-0000000000000000000000000000000000000000-1-1 node scripts/check-preview-build.mjs
```

现有检查与地图命令：

```bash
node --test scripts/*.test.mjs
# 也可以按模块运行：
npm run test:map
npm run test:plan
npm run test:indoor
npm run test:drawer
npm run test:osm
npm run test:composer
npm run test:favorites
npm run test:feedback

# 修改手绘资源生成算法后重新生成已提交的 PNG：
npm run sketch:prepare

# 从已提交的离线快照重新生成 campus.json，不访问网络：
npm run map:prepare
# 主动访问 Overpass、更新两套快照并重新生成地图：
# npm run map:download
```

地图脚本读写 `src/assets/maps/`；下载会修改快照，普通页面演示和构建无需下载。当前没有独立格式或 lint 脚本。依赖、dist、`.env` 等忽略规则见 `frontend/.gitignore`；TypeScript 使用根目录 `tsconfig.json`（solution）引用 `tsconfig.app.json` / `tsconfig.node.json`，与 `vue-tsc -b` 一致；缓存位于 `node_modules/.tmp/` 或 `*.tsbuildinfo`，不应提交。

### 页面按需加载与启动开销

路由（`src/router/index.ts`）用 `import.meta.glob('../pages/*Page.vue')` 按需加载页面组件：首次进入某页时才请求该页分包。页面元数据仍由各 `*Page.vue` 的 `export const pageMeta` 维护，`scripts/page-meta.mjs` 的 `?page-meta` 虚拟模块只提取这份对象字面量供路由建表，不导入组件与依赖；`pageMeta` 因此必须是直接的对象字面量，不能引用其他变量。新增页面仍无需修改共享路由清单。

- 分包加载超过 150 ms 才显示“页面加载中…”；失败或超过 20 s 显示“页面加载失败”和“重新加载”按钮（整页刷新重新请求）。同一文档内浏览器会缓存失败的模块请求，对同一地址再次 `import()` 不会重新发请求，所以重试由整页刷新完成。
- 开发服务器下修改 `pageMeta` 会整页刷新；只改模板或组件仍走常规 HMR。
- 验证：`node --test scripts/page-meta.test.mjs` 检查全部页面 `pageMeta` 可提取且 key/id 唯一；`npm run build:preview` 后入口 `assets/index-*.js` 约 50 kB，各页面为独立分包（`MapPage-*.js`、`CalendarPage-*.js`、`InterestsPage-*.js`、`MorePage-*.js` 等）。`#/calendar`、`#/interests`、`#/more` 路由直达只请求 `index`、公共分包与自身页面分包，不再加载 `CampusScene`（Three.js）、`campus.json` 和 `landscape`；地图是默认首页，其首屏仍需这些地图资源。

## 内部调试工具与构建模式

同一份源码通过构建配置生成不同产物。代码分支负责协作，Vite mode 负责选择客户端构建配置，部署环境负责 API 配对；不为测试按钮维护独立的业务代码分支。

| 模式 | 配置文件 | `VITE_INTERNAL_TOOLS` 默认值 | 操作 |
| --- | --- | --- | --- |
| development | frontend/.env.development | true | `npm run dev`，本地开发 |
| preview | frontend/.env.preview | true | `npm run build:preview`，本地测试构建及服务器预览 |
| production | frontend/.env.production | false | `npm run build:production`，移除内部工具的候选产物 |

这三个文件只存公开、非敏感的模式配置并提交 Git。`.env` / `.env.local` 留给本机配置。通常只需按 `.env.example` 配置 API 地址，不必手动设置内部工具开关。mode 专属文件优先于通用 `.env`；执行命令时已有的同名环境变量优先级最高。开关按字符串 `true` / `false` 解析，不能用 `Boolean('false')`。

从 frontend/ 执行完整测试构建教程：

```bash
npm ci
npm run build:preview
npm run check:internal-tools -- true
npm run preview
```

打开 `http://127.0.0.1:8766/`，进入样例 → 我的 → 帮助与反馈，应显示接口连通性测试。按 API 联调章节启动后端并测试 hello。`npm run preview` 仅提供已生成的文件，不选择构建模式，也不会替你重新构建。

验证移除内部工具的候选产物：

```bash
npm run build:production
npm run preview
```

`build:production` 自动检查输出 JS/CSS/HTML，包括异步 chunk，确认测试组件和 hello 测试请求代码的标记均不在产物中。浏览器刷新后进入帮助页，仍有正常帮助内容，接口测试、内部版本信息和测试按钮均不出现。每次构建会替换 dist；测试报告必须记录模式和提交 SHA，不能把旧浏览器页或上一次构建当成新结果。

预览配置的固定后端 URL 允许 `be-<40位提交SHA>` 和 `be-<40位提交SHA>-<32位分支摘要>` 两种实例标识，网页与 Android 均校验 origin、路径与提交 SHA。应使用控制器返回的 `api_base_url`，不能从 `backend_sha` 自行拼接地址。分支数据库生命周期与兼容要求见[部署控制契约](../deploy/CONTROL_API.md#后端控制接口)。

普通 `npm run build` 默认使用 production。现有课程机构建在进程环境设置 `VITE_WEB_PREVIEW=true`，Vite 因此默认选择 preview，保留旧构建命令兼容；显式 `--mode` 优先。`VITE_WEB_PREVIEW` 控制网关资源路径与 runtime-config.json，`VITE_INTERNAL_TOOLS` 控制用户可见的内部工具，二者不是同一开关。仅选择 preview mode 不会强制读取服务器配置，便于本地静态联调。

临时隐藏本地工具可运行 `VITE_INTERNAL_TOOLS=false npm run dev`，停止后再次正常启动恢复默认。构建时值为空、拼错或 production 模式强行开启工具会报错，修正配置后重试。不要在通用 `.env` 固定启用工具，避免影响其他模式。

新增调试功能按下面的规则实施：

1. API 探针、后端选择、内部版本面板等开发入口放在独立组件中，不加入普通用户流程。
2. 在统一开关为 true 时条件动态导入并渲染组件。业务 API 请求与业务权限逻辑独立维护，不能受调试开关影响。
3. 配套扩展产物检查中的独有标记，分别验证 preview 存在、production 不存在；关闭时调试模块、请求代码与专属样式均应从构建产物移除。
4. 不使用 CSS 隐藏代替构建剔除，不在运行时网页配置里重新启用正式包已移除的工具。`import.meta.env.PROD` 仅指优化构建，preview 同样可为 true，不能据此区分用户版与测试版。
5. PR 记录两种构建的真实结果和必要浏览器步骤，成员正式评审按贡献流程执行。

当前 production 只是关闭内部工具的客户端构建，仍含样例业务数据；不代表已接正式 API、已完成业务验收或已建立正式部署。正式 API 配置、版本元数据、签名与发布工作流在对应后续任务接入。未来构建复用必须同时核对 SHA、客户端目标与构建模式，不能把同一 SHA 的 preview 包当成 production 包。

参考：[Vite 环境变量与模式](https://vite.dev/guide/env-and-mode)。

## 目录与模块

账号偏好、首次引导、推荐与 Android 本地提醒见[个性化与提醒验收](src/pages/more/README.md#个性化与提醒验收)。消息入口为顶部铃铛；网页仅应用内通知，本期不提供远程系统推送。

兴趣广场的真实内容查询和原文阅读见[页面说明](src/pages/interests/README.md)，API 调用见[请求模块](src/api/README.md#兴趣广场内容)。

地图、日历及收藏的真实活动共用[活动详情](src/pages/detail/README.md)，其中维护公开读取、错误状态、返回上下文及专项验收步骤。

客户端迁移基线为 design 分支 `4d95af0`，后续业务实现维护在 frontend；design 保留为原型参考。

| 位置 | 用途 |
| --- | --- |
| src/pages/ | 页面及页面专属子组件；保留哈希路由和 pageMeta 元数据 |
| src/components/ | 跨页面公共组件 |
| src/api/、src/types/ | 请求、API 配置、错误处理及接口类型 |
| src/data/ | 明确标注的演示数据 |
| src/platform/ | [Web / 原生能力适配](src/platform/README.md) |
| src/plugins/ | 手绘等 Vue 插件 |
| src/assets/ | 地图、字体和图片，保留来源与许可证 |
| scripts/ | 资源处理、构建校验和行为测试 |
| android/ | Capacitor Android 工程；iOS 后续创建 |

新增业务、接口和平台代码使用 TypeScript，既有 JS/MJS 逐批迁移。页面专属组件留在对应页面目录。资源迁移同步导入、许可证输出和处理脚本，移除个人机器路径；地图分发保留可见 OSM 署名。

模块说明：[API 调用](src/api/README.md)、[Android 工程](android/README.md)、[手绘 UI](src/plugins/README.md)、[静态装饰资源](src/assets/sketch/README.md)、[地图](src/pages/map/README.md)、[建模](src/pages/map/MODELING.md)、[Agent 页面](src/pages/agent/README.md)、[个人页](src/pages/more/README.md)、[字体](src/assets/fonts/README.md)、[地图许可](src/assets/maps/LICENSE.md)。

## 手机网页与原生工程

### 开屏动画与排查

浏览器里，`index.html` 在 Vue 脚本加载前显示黄底 Logo。加载超过 1 秒才显示“加载中”，15 秒仍未就绪则显示重试。窄屏铺满视口；宽于 600px 时黄底只覆盖与 `.phone-shell` 相同的手机框，外围保持纸张底色。Android 安装包不使用这段网页开屏，气球由原生层绘制，见 [Android 启动配置](android/README.md#开屏与原生启动配置)。Logo 来源为 `src/pictures/logo4-main-ui-palette-v2.png`；`src/assets/splash-logo.webp` 是由原图缩至 600×600、质量 90 导出的启动专用资源，修改品牌图时需重新生成并核对外观。右上三条彩线的显隐区域按原图 1254×1254 坐标绘制；更换构图时要重新核对遮罩。该图片与 Android 启动器图标、旧 `res/drawable*/splash.png` 分属不同资源。

需要更新启动图片时，在 `frontend/` 执行 `cwebp -q 90 -m 6 -resize 600 600 src/pictures/logo4-main-ui-palette-v2.png -o src/assets/splash-logo.webp`，再把同一文件复制为 `android/app/src/main/res/drawable-nodpi/startup_logo.webp`，并检查遮罩及 320–430px 的显示。普通构建由 Vite 将已提交的 WebP 输出为 `assets/splash-logo-<hash>.webp` 并改写 HTML 地址；不要放回 public 根目录，否则网页发布器会拒绝该图片。构建钩子会检查图片路径与实际文件，回归执行 `node --test scripts/startup-build.test.mjs`，不要求安装 `cwebp`。

入口在运行配置、Vue 挂载和首次路由准备完成并绘制后移除开屏层。会话恢复在后台进行，不挡住地图和日历。不会为播放完整动画增加固定等待。页面启动超过 15 秒或初始化异常会显示“重新加载”，Logo 图片加载失败也不阻止页面启动。系统开启“减少动态效果”时显示静态 Logo 和完整省略号。已在内存中的应用从后台返回不重新执行网页入口。

地图或日历能打开但“我的”仍提示重试时，先检查 `GET /auth/me` 是否超时、返回服务错误或缺少账户信息。恢复网络或修正配置后重新加载资料，无需手动清除登录凭据。另一标签页换号后，即使停在公共页面，通知同步也要等待新身份验证。详见[账户认证](src/api/README.md#账户认证)。

若一直停在开屏，先看“重新加载”是否出现，再检查浏览器控制台、`splash-logo.webp` 请求、运行配置及会话请求。网页预览检查初次加载、缓存后刷新、无网络和减少动态效果；Android 原生启动衔接及真机记录见 [Android 启动配置](android/README.md#开屏与原生启动配置)。

应用外壳 `.phone-shell` 在移动端全高铺满视口，使纸张底色 `#f8f4ea` 自然覆盖系统状态栏与底部导航条区域；系统安全区统一归一化为 `--safe-top` / `--safe-bottom`，仅在页眉 `.app-header`、底部导航 `.bottom-nav` 及无导航焦点页/浮层内部消费一次，不在 `body` 与子组件上重复扣除（避免 Android WebView 140+ 同时暴露 `env(safe-area-inset-*)` 与 `--safe-area-inset-*` 时产生双倍顶部留白或露出白底）。Capacitor `SystemBars` 与 Android `AppTheme.NoActionBar` 固定浅色栏样式（深色状态栏图标）与同色窗口背景，防止系统深色模式下状态栏文字隐身。页眉和底部导航位于内容滚动区域之外，页面在 `.page-main` 或各页面内部的滚动容器中滚动；根页面禁止滚动和越界回弹，桌面预览（`>= 600px`）仍保留外围留白并在外壳内归零安全区。

布局回归：在 Vite 页面进入“我的”等显示底部导航的页面，在 Console 执行 `await (await import('/scripts/viewport-scroll.browser.mjs')).verifyViewportScroll()`，检查无安全区及上下 40/34px 安全区时外壳铺满视口、页眉仅单次偏移安全区高度、内容可滚动且导航位置不变。另在 Android 上反复上滑、下拉内容至边界，确认导航不移动、顶部不露白；切换页面、系统浅色/深色模式、横竖屏及键盘弹出收起后重复检查。

手机浏览器预览先构建，再执行 `npm run preview:phone`，使用电脑局域网 IP 和 8766 端口访问；网络与防火墙需允许连接。Android 工程位于 android/，SDK、IDE、本地 debug 和分发包步骤见[Android 教程](android/README.md)。网页演示的数据边界见[架构说明](../docs/architecture.md#当前结构与数据边界)。


## 登录注册布局与验证

登录页收紧品牌区与表单间距，输入字号保持 16px，可点击控件至少 44px；安全区由应用外壳统一扣除，页面不再重复扣除。默认字号、键盘收起时，360×640 和 390×844 的登录/注册均应一屏展示。320px 窄屏、横屏、键盘压缩、长错误提示与放大字体允许 `.onboarding-body` 滚动，不能裁掉提交按钮。

登录页「忘记密码？」进入重置表单（校园邮箱、重置验证码、新密码、确认密码），成功后切回登录并要求用新密码重新登录；重置表单沿用同一布局约束，需在相同尺寸下单独检查滚动与提交按钮可见性。

从「我的」未登录引导进入登录页时携带 `returnTo`，只接受 `/more` 与白名单 `pane`；登录成功或注册完成引导回到该目标，「暂不登录，返回“我的”」回到 `/more` 首页以免再次触发引导，其他入口仍回地图。资料、兴趣、通知和收藏面板共用同一白名单；恢复临时失败保留令牌并允许重试，只有 `401` 清理账号。专项替身与真实后端操作见[个人页回归](src/pages/more/README.md#网页登录往返与会话回归)。

本地 Vite 页面可运行 `await (await import('/scripts/account-layout.browser.mjs')).verifyAccountLayout()` 检查当前视口的登录/注册、安全区及错误提示；配合浏览器分别设为上述尺寸、320×568 和 360×320，放大字体后确认仍可滚动到提交按钮。实际 Android 输入法、系统字体缩放及安全区需另行真机验收。鉴权生命周期测试见[API 模块](src/api/README.md#账户认证)。

### 日历真实活动联调

日历使用标准后端 `/content/calendar`，与地图、详情、收藏共用活动 UUID。地图要求已解析地点和明确时刻，并按附近半径筛选；日历不要求定位，按可见日期范围和来源筛选，因此数量可不同。仅日期显示“具体时间未提供”，明确全天单独标明，跨日活动只在月历和周历标出首日与末日。点选活动期间的任意一天，下方当天列表均会显示该活动。按北京时间计算，恰在零点结束时，前一天是末日。周视图将全天/跨日/时刻未知放在独立栏，与小时格互斥，同一活动同一天只显示一次；有时刻的活动标出实际开始时间，不把无时刻活动安排到08:00。延期未定和无日期活动从“查看时间待定活动”进入，取消条目灰化但仍可查看依据。

先按[信息系统说明](../backend/app/services/content/README.md#活动变更与有效版本109)迁移并准备独立开发数据，再将 `VITE_API_BASE_URL` 指向配对后端并启动 Vite。打开 `/#/calendar`，按以下步骤回归：

1. 月/周切换、前后翻页和选择日期；切来源后进入真实活动详情，再返回，核对日期、月份、视图和筛选不丢失。
2. 用超过100条同日的独立开发活动核对分页完整；分别验证仅日期、明确全天、跨日、北京时间23:30到次日00:30、恰在零点结束及缺少结束时间。开发数据应明确标记，不能改真实公告日期冒充近期活动。
3. 验证线上及地点未匹配活动可见，未知日期单列；取消仍在原日期标记，延期不再占旧日期，改期/换地点和收藏状态一致，详情展示变更摘录与来源。
4. 320px/390px 检查无横向溢出、卡片及收藏按钮有内边距；断网、超时、无数据、404和重试分别有提示，不出现演示正文或评论。Android 原生返回、安全区、外链往返另行实机验证。
5. 跨北京时间零点或切回前台后，核对“今天”和活动变更已更新，所选日期、来源、待定模式及月/周视图仍保留。保持页面可见时手动调整设备时间，最多一分钟后会重新核对日期。断网后回到页面，同一范围的上次结果应有过期提示；切换范围应清空旧结果。恢复网络或点击“重新加载活动”后核对最新状态。

运行 `node --test scripts/calendar*.test.mjs scripts/favorites.test.mjs` 验证日期边界及收藏状态，执行 `npm run build:preview` 和 `npm run build:production` 验证类型及产物；网页替身测试不代表真实后端或 Android 已通过。
