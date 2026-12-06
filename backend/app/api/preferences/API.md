# 账号偏好

`GET /preferences/me` 与 `PATCH /preferences/me` 使用账户 Bearer，成功响应 `no-store`。未登录/过期返回401，无数据库503，无效字段422。首次读取返回默认值，不伪造已选择兴趣或身份。

字段：`identity`（unspecified/undergraduate/postgraduate/staff/alumni/visitor，默认unspecified，用户自述）、`personalized`（true）、`direction`（interest/explore，默认interest）、`use_identity`/`use_interests`（true）、`reminders`/`recommendations`（false）、`advance_minutes`（15/30/60，默认30）、`quiet`（false，开启后北京时间22:00—08:00）、`onboarding_completed`（false）。PATCH只修改出现字段，不接受null/未知字段；可同时提交`interests`（现有目录真实ID，整体替换），与偏好原子保存。性别、院系不收集；身份不代表资格认证。原有资料/兴趣 API 保持兼容。

关闭个性化后返回通用候选，不使用身份/兴趣；关闭其中的数据使用开关不删除既有选择。定位仍由客户端设备级 #106 开关控制，只在允许且位置有效时主动附带；推荐不启动位置采集，服务端不保存位置。注销级联清理偏好和应用内通知。
