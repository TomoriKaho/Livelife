# 本地提醒与应用内通知（本期范围）

本模块均需账户Bearer；不接受客户端user_id。401失效、404不存在/其他账号通知、422无效参数、503数据库未配置。成功no-store。无远程系统推送、设备推送令牌或供应商配置；`remote_push_available=false`。

- `POST /notifications/sync`：同步本账号应用内通知并返回当前本地提醒计划，不调用模型、不请求系统权限。
- `GET /notifications/reminder-plan`：按最新收藏/偏好/有效活动重新计算并保存本账号计划，返回owner、items（id、activity_id、title、body、at、start_at、revision）、as_of、limited。未来30天最多50个；limited=true明确表示需后续同步，不以部分计划冒充全部。
- `GET /notifications?limit=30&offset=0`：应用内分页，包含id、activity_id、kind、title、body、created_at、read、target_kind（activity/article）、source_url，及unread/next_offset；限额1—100。内容可能随撤销与偏好改变，非快照分页。文章跳来源，活动跳统一详情。
- `PUT /notifications/{id}/read`：幂等标记本人通知，204；不泄露其他账号通知。

提醒只针对有效收藏、明确未来开始时刻，时间未知不猜。默认为关闭、提前30分钟；拒绝系统权限仍可使用应用内通知。免打扰按北京时间22:00—08:00顺延；若顺延时活动已开始，不补发正常开始提醒。改期重新排期，取消/延期未定/不可用/取消收藏撤销待发计划；变更通知应用内仍可查。幂等键防止重复同步新增相同通知。

Android原生本地计划由设备系统执行，但无精确闹钟保证；系统休眠/权限/厂商限制可能延迟。联网前台、收藏写入、偏好变化时同步。没有远程通道时，应用完全退出或离线期间的服务端变更无法立即撤销设备中已安排的提醒；下次联网打开后同步。退出/切账号清理本机计划，其他设备离线时需各自同步；卸载后由系统清理。网页仅应用内通知，iOS本期未实现。
