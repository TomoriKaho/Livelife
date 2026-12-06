# Android 开发与测试包使用

定位偏好回归：首次使用且没有保存偏好时确认应用主动请求定位；已有关闭偏好时重启不得再启动定位。进入“我的 → 账户与隐私”，分别检查精确/粗略授权、拒绝、系统定位关闭及重试。关闭后确认地图蓝点与附近结果清除，Agent 新请求不附带位置；在获取中关闭，迟到位置不得恢复。反复开关、切页、重启、登录/切换账号及前后台切换后确认关闭偏好仍有效、开启只恢复一个共享监听。无定位时仍可浏览地图、日历和提问。记录设备、Android/WebView、APK 版本、步骤和未测项；浏览器替身结果不代替真机验收。偏好及位置边界见[平台定位](../src/platform/README.md#前台定位)。

本目录是 Capacitor Android 测试工程。网页、APK 和后端有各自版本；只验收分发 APK 时无需安装 Android Studio。启用证据、下载地址和配对规则见[部署入口](../../docs/deployment.md)，签名及控制工具由[分发维护说明](../../deploy/ANDROID.md)维护。

本地活动提醒使用 `@capacitor/local-notifications`，需重新构建安装包；应用内开关与系统通知授权分别管理。不申请精确闹钟特权，不提供远程推送，验收步骤和离线限制见[本地提醒](../src/platform/NOTIFICATIONS.md)。

## 1. 根据分工准备环境

只开发 Vue 页面：按[前端 README](../README.md#运行环境与安装)准备 Node/npm 并启动网页。只验收 APK：有 Android 手机和浏览器即可，不需要 Android Studio。

负责原生适配、插件、权限和调试的成员安装 Android Studio 2025.2.1 或更新的稳定版。Mac 选择与 CPU 匹配的 Apple Silicon/Intel 安装包。首次启动完成 SDK 安装向导，再进入 SDK Manager 安装：

- Android SDK Platform 36；
- Android SDK Build-Tools 36.0.0；
- Android SDK Platform-Tools（含 adb）；
- Android SDK Command-line Tools；
- 没有手机时安装 Android Emulator，并在 Device Manager 创建模拟器，Apple Silicon 选择 ARM64 镜像。

项目使用 JDK 21、Gradle 8.14.3、Android Gradle Plugin 8.13.0。在 Android Studio → Settings → Build, Execution, Deployment → Build Tools → Gradle 中选择 JDK 21；如果自带 JDK 不是 21，通过下载 JDK 或本地路径指定。不要为了本机 IDE 版本随意升级仓库的 Gradle、SDK 或 Capacitor 版本。

Mac 的 SDK 默认位于 `~/Library/Android/sdk`。Android Studio 可生成未提交的 android/local.properties；终端构建需设置 ANDROID_HOME 和 JAVA_HOME，例如：

```bash
export ANDROID_HOME="$HOME/Library/Android/sdk"
# 换成你实际安装的 JDK 21 路径；先确认 java -version 为 21。
export JAVA_HOME="$(/usr/libexec/java_home -v 21)"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"
java -version
adb version
```

Android Studio 内置 JDK 不一定被 java_home 识别，可直接指定其真实路径。Windows/Linux 从 SDK Manager 查看 SDK 路径，配置相同变量。无需安装系统 Gradle：本地命令使用仓库提交的 Gradle Wrapper。

## 2. 本地运行到手机或模拟器

在 frontend/.env.local 中配置手机可访问的后端，示例：

```dotenv
VITE_API_BASE_URL=https://192.144.253.40/api/staging/
```

该地址是共享测试后端，会随 main 更新。APP 内 localhost 指手机自身，不是开发电脑。本地工程未开启 HTTP 网络例外；使用项目 HTTPS 入口。真实业务能力以配套后端的迁移和配置为准。定位按应用开关前台监听，地图、推荐与 Agent 可消费已授权位置；不提供后台定位。通知仅提供应用内消息和 Android 本地提醒，不能将本地构建成功作为实际通知已送达的证据。

```bash
cd frontend
npm ci
node --test scripts/*.test.mjs
npm run android:sync
npm run android:open
```

android:sync 会构建 preview 网页并执行 Capacitor sync；修改网页后重新同步，Android Studio 里的原生工程才会包含最新页面。不要设置 VITE_WEB_PREVIEW=true，否则资源会指向网页专用的远程构建路径。

在 Android Studio 打开 frontend/android，等待 Gradle 同步完成，选择设备后点击 Run。也可以：

```bash
npm run android:debug
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

真机：在手机“关于手机”连续点击版本号开启开发者选项，打开 USB 调试，用数据线连接并在手机确认电脑的调试授权。`adb devices` 应显示设备为 device；unauthorized 需要在手机确认。模拟器在 Device Manager 点击启动后会出现在设备列表中。

本地 debug 包名为 io.github.tomorikaho.livelife.dev.local，名称“Livelife 本地调试”；团队分发包名为 io.github.tomorikaho.livelife.dev，名称“Livelife 测试”。两者可以共存，签名和数据独立。本地 debug 由 Android 工具自动签名，分发包由腾讯云专用测试密钥签名；开发者不需要索取服务器私钥。

### 开屏与原生启动配置

`AppTheme.NoActionBarLaunch` 经 `MainActivity` 的 `SplashScreen.installSplashScreen()` 只显示纯黄 `#FDE554`。图标仍是透明的 `startup_blank`，因为 Android 12 会把启动图标裁进圆里，不能铺开网页里那只气球。系统黄底退出后，`StartupSplashView` 盖住整个窗口，用 `drawable-nodpi/startup_logo.webp` 画气球、漂浮和右上彩线；WebView 背景同为 `#FDE554`，避免露出白底。网页入口在 Android 上会立刻移除 `index.html` 的开屏节点，界面就绪后调用 `StartupSplash.dismiss()` 让原生层淡出。超过 1 秒显示“加载中”，超过 15 秒或初始化失败显示蓝色“重新加载”，点击后重新加载 WebView。浏览器仍使用网页开屏，规则见[前端开屏说明](../README.md#开屏动画与排查)。启动器图标仍由 `mipmap/ic_launcher*` 独立维护。旧 `res/drawable*/splash.png` 不再作为启动画面来源。更换气球图时，按前端说明重新导出 WebP，并覆盖 `startup_logo.webp`；彩线遮罩坐标与 `index.html` 的 1254 视图一致。

改动原生开屏、主题或启动器图标后需重新构建并安装 APK；只刷新网页预览无法验证 Android 启动画面。真机分别记录首次冷启动、结束进程后重开、后台返回、屏幕旋转、安全区、深浅色系统栏和减少动态效果下的衔接与耗时。主界面可用时动画应及时退出，网络失败不能永久卡住；网页模拟不能代替 APK 结果。

原生开屏由所属 `MainActivity` 持有，销毁时清除引用、移除 View 并停止动画和定时器；插件没有跨 Activity 的静态 View 或待处理命令，旧桥的迟到调用不能操作新 Activity 的开屏。连接专用测试设备后，在本目录执行 `./gradlew :app:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.class=io.github.tomorikaho.livelife.dev.StartupSplashLifecycleTest`，验证启动中销毁、替换后的迟到回调和正常关闭。该测试会启动和关闭本地 debug 应用，请使用测试设备；它不替代上述真机视觉验收。

若 Gradle 的设备执行插件尚未缓存，也可构建 APK 后通过标准 instrumentation 执行同一组测试（指定专用设备的 `ANDROID_SERIAL`，或为各条 adb 命令加 `-s`）：

```bash
./gradlew :app:assembleDebug :app:assembleDebugAndroidTest
adb install -r -t app/build/outputs/apk/debug/app-debug.apk
adb install -r -t app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
adb shell am instrument -w -r -e class io.github.tomorikaho.livelife.dev.StartupSplashLifecycleTest io.github.tomorikaho.livelife.dev.local.test/androidx.test.runner.AndroidJUnitRunner
```

输出应为 `OK (3 tests)`，不能仅凭 adb 的进程退出码判定成功。

### 地图定位坐标

Android 位置通过项目内的 `DeviceLocationPlugin` 订阅系统 GPS 和网络提供器，不依赖 Google 融合定位调用返回。插件注册、超时、前后台释放和真机排查见[平台定位说明](../src/platform/README.md#android-首次定位超时排查)。修改原生插件后必须重新构建并覆盖安装 APK；仅同步网页资源不能更新手机中的原生代码。

Android 原生定位和包内 OSM 离线地图统一使用 **WGS-84**。在 Emulator Extended controls 或 `adb emu geo fix` 中手工测试时也输入 WGS-84，不能把高德、腾讯等常见 GCJ-02 坐标直接写入。博雅塔可作为固定检查点：WGS-84 为纬度 `39.992637`、经度 `116.305783`；其常见 GCJ-02 值 `39.993923, 116.311832` 直接输入会向东北偏移约 500 米。

```powershell
adb -s emulator-5554 emu geo fix 116.305783 39.992637 # 顺序为经度、纬度
```

查看原生日志：Android Studio 的 Logcat 选择设备和应用；也可执行 `adb logcat`。在电脑 Chrome 的 chrome://inspect/#devices 调试本地 debug WebView。团队 release 测试包不开放远程 WebView 调试，问题用版本、现象及日志记录。

## 3. PR 的自动测试包

前端/原生相关 PR 创建、更新或重开后，等待本次 SHA 的 Frontend checks、Android checks 及发布结果。后端配套未就绪时先等待，后端-only PR 按下一节手动触发。

从 PR 同一条自动评论或 Actions Summary 打开下载页，核对 versionCode、客户端 SHA、后端模式/SHA/API 和有效期。手机扫码进入下载页，再下载 APK。网页预览和 APK 下载是两个入口；页面更新不会改变已经安装的包。稳定下载地址与默认配对见[Android 下载入口](../../docs/deployment.md#android-下载入口)，构建与签名流程见[分发维护说明](../../deploy/ANDROID.md#发布顺序与恢复)。

## 4. 手动选择客户端与后端

仓库 → Actions → Preview environments → Run workflow，工作流分支选择 main；operation 选择 android-build。

| 输入 | 填法 |
|---|---|
| client_ref | 客户端分支、Tag 或完整 SHA，默认 main |
| frontend_pr | 希望记录下载入口的 PR 编号；后端-only PR 也可填；留空生成独立临时下载页 |
| backend_target | default 沿用配对；staging 使用共享后端；pr-42 解析 #42 已部署版本；be-完整SHA 使用已有固定实例 |
| frontend_branch | Android 手动构建无需填写 |

页面中的 backend_target 初始值是 staging；希望沿用已有配对时，手动改为 default。

例如 #42 只有后端改动：client_ref=main、frontend_pr=42、backend_target=pr-42。点击运行，系统确认 #42 是同仓库打开的 PR、其当前后端版本已经部署，再固定该 SHA。结果显示在本次 Actions Summary 及 #42 自动评论里。

指定 pr-42 不意味着跟随 #42：后续 #42 更新后要重新运行，才能得到连接新版后端的新 APK。default 保留已显式指定的目标。staging 跟随 main；实际 hello 响应 SHA 会显示在 APP 内。

不能为 fork 自动取得签名或部署权限；维护者先将要验证的代码导入同仓库分支，再按普通流程构建。

## 5. 下载、安装和覆盖升级

1. 手机扫码或打开 PR 下载页，核对客户端 SHA、后端和有效期。
2. 点击“下载 APK”。浏览器可能提示安装包风险或需要授权：在系统设置中允许当前浏览器“安装未知应用”。测试结束后可关闭该授权。
3. 打开下载的文件并安装“Livelife 测试”。Android 7/API 24 是工程最低版本，设备 WebView、根证书和地图性能仍需实际验证。
4. 在“我的 → 帮助与反馈 → 接口连通性测试”核对 versionCode、客户端 SHA、后端模式及加载时 SHA，再点击测试连接。
5. 记录实际响应后端 SHA 和测试步骤，避免只依据下载页判断手机里已经更新。

所有 PR 共用一个团队测试应用。新 APK 的 versionCode 全局递增，正常覆盖安装会保留该应用数据。不同 PR 不能作为两个独立测试应用同时安装；本地 .local 调试包可以与它共存。

旧 APK 可能比手机上已有包的 versionCode 小，系统会拒绝降级。需要切回旧代码时，手动选择旧客户端 SHA 重新构建，得到更大的 versionCode。不要把卸载重装当作无损切换：卸载会清除应用数据。若遇到签名不一致，先确认安装的是本地 debug 还是团队包，不要索取或重建团队签名私钥。

默认测试包 7 天到期；main 最新成功包永久保留，被替换的旧 main 包再保留 7 天。PR 关闭/合并会撤销该 PR 的入口并释放包。手机不会自动卸载，到期或关闭后接口测试明确提示失效，重新下载新包；内置样例页面仍可查看。

安装包引用与网页引用独立，不根据访问人数计算。仍有效的包保留固定后端；释放最后一份引用后，后端经过宽限期再清理。

## 6. 失败、重跑与上一成功包

打开 PR 的 Android 状态及 Preview environments 日志，区分排队、依赖安装、Gradle、产物校验、签名与发布失败。本次失败时，页面和评论保留上一成功包，并明确它不代表最新提交。

- 自动请求失败：重跑原 Frontend build request 的全部 jobs，或在该分支手动运行 Frontend build request，再查看 Preview environments。
- 想强制重新生成 APK：使用上一节 android-build；版本号会递增。
- 只重跑 Preview environments 的旧自动通知，可能复用原请求/任务；不要把它当作“强制重新构建”。
- 排队或超时失败先查看错误阶段，确认资源和下载条件后重新发起；具体预算和锁排查见[分发维护说明](../../deploy/ANDROID.md#android-启用和排查)。
- 后端没有部署成功时不能默默换成 staging；先修复后端或主动选择可用目标。
- 下载页不可用或 APK 状态读取失败时，先检查网络、有效期和 PR 是否已关闭，不通过关闭版本校验掩盖问题。

Actions 附件只保存日志和版本/校验记录 7 天；APK 从下载页分发，正式 Release 另按发布流程提供。

## 真机验收

安装后按[真机验收记录](../../docs/testing.md#真机验收记录)核对版本、页面、地图、返回键和真实 hello。地图定位改动还要授予位置权限后在 2D、3D 中缓慢旋转设备，确认方向标连续更新；旋转屏幕、后台再回前台、离开再回到地图后重复确认。手绘或缓存改动另按[手绘模块](../src/plugins/README.md#android-手绘渲染回归)和[旧装饰缓存处理](../src/assets/sketch/README.md#旧版本缓存处理)回归。网页构建与原生同步、签名后分发的流程参考 [Capacitor 文档](https://capacitorjs.com/docs/basics/workflow)。
