# Android 本地提醒与应用内通知

本期支持 Android 系统本地提醒及全平台应用内消息，无远程系统推送、无iOS实现。接口及时间规则以[通知契约](../../../backend/app/api/notifications/API.md)为准，设置和联调从[个人页验收](../pages/more/README.md#个性化与提醒验收)进入。

`notifications.ts` 适配 Capacitor 官方 `@capacitor/local-notifications` 8.3.1。`reminder-plan.ts` 在修改系统闹钟前校验整个计划；`reminder-scheduler.ts` 串行操作系统、按用户/活动/版本/排期指纹去重，只清理本模块拥有的待发计划。旧账号请求及退出期间迟到的系统回调不能恢复提醒。切账号清理本机待发与已送达提醒；通知点击先核对当前账号归属，再打开统一活动详情。

启动/回到前台、联网重新打开、收藏写入及偏好更新会同步。Android13及以上需通知权限，只有用户主动开启/申请时请求；后台同步只检查，不弹权限窗。普通提醒明确使用 `isExactNotification=false`，Manifest 合并时移除插件默认的特殊精确闹钟权限，避免要求额外系统访问。系统节电可能延迟，不承诺精确时刻送达。重启恢复交给插件；系统强制停止、卸载、关闭通知等以系统行为为准，下次打开再核对。

本期没有远程通道：应用完全退出或离线期间无法知道服务端改期、取消及另一设备的取消收藏。已安排的旧提醒可能仍送达，下一次联网前台同步后撤销/重排；应用内变更依据仍可查。不能用本地定时器冒充远程推送或保证实时撤销。

安装/构建：按前端 README 安装锁定依赖，执行 `npm run build:preview`、`npx cap sync android` 后重打 APK；仅替换网页服务器不会更新已安装原生插件。[官方插件说明](https://capacitorjs.com/docs/v8/apis/local-notifications)提供平台权限及节电限制，实际版本以锁文件为准。`node --test scripts/reminders.test.mjs` 使用调度适配器测试去重、权限拒绝、取消与并发，不能代表系统实际送达。
