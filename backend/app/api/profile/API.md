# 个人资料 API

基址使用后端 API 基址，不含部署前缀。本模块维护兴趣标签目录，以及当前登录用户的资料读取与更新；成功及错误响应遵循 FastAPI 的 JSON 结构，不增加统一响应包裹。

身份说明：`GET /profile/me` 与 `PATCH /profile/me` 使用 `Authorization: Bearer <access_token>`，令牌由[账户与认证 API](../accounts/API.md)签发。[deps.py](deps.py) 复用账户模块的 `get_current_user` 完成会话校验并返回用户标识，缺少、撤销或过期会话返回 401；`user_profiles.user_id` 通过 `0004_profiles` 迁移关联 `users.id`（级联删除）。

## `GET /profile/interests`

兴趣、个性化与通知偏好联合保存及可选校园身份见[偏好 API](../preferences/API.md)。本模块原有字段保持兼容，身份不补入昵称/简介，也不收集性别或院系。关闭兴趣用于推荐不会删除已保存的兴趣。

无需登录。返回固定兴趣标签目录，供页面勾选：

```json
[{"tag":"sport","label":"体育运动"},{"tag":"film","label":"电影放映"}]
```

标签标识与 `frontend/src/pages/onboarding/options.js` 的 `interests` 一致；服务端以本目录为唯一校验来源。

## `GET /profile/me`

需要 Bearer 令牌。首次读取时创建空资料及默认头像。响应：

```json
{"display_name":"","bio":"","interests":[],"avatar_id":"student"}
```

## `PATCH /profile/me`

需要 Bearer 令牌。请求字段均可省略，只更新出现的字段：

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| `avatar_id` | string | 仅 `student`（燕园同学）、`star`（小星星）、`leaf`（小树叶）；不可为 null，省略则保留已有选择 |
| `display_name` | string | 去除首尾空格后 1–32 字符 |
| `bio` | string | 去除首尾空格后不超过 200 字符 |
| `interests` | string[] | 不超过 10 个、必须来自标签目录、不可重复；整体替换已有选择 |

成功返回更新后的同一结构；`interests` 按标签目录顺序返回。

| 条件 | 状态码 | 说明 |
| --- | --- | --- |
| 成功 | 200 | 返回更新后的资料 |
| 兴趣标签不在目录内或重复 | 400 | `detail` 说明原因 |
| 缺少、失效或过期凭证 | 401 | 响应带 `WWW-Authenticate: Bearer` |
| 字段类型或长度不符合约束 | 422 | FastAPI 校验错误 |
| 未配置数据库 | 503 | `detail` 为 `Database is not configured` |

资料与兴趣写入在同一次事务内完成；兴趣整体替换不保留旧标签。受保护接口响应带 `Cache-Control: no-store`。

## 内置头像与兼容性

`0017_profile_avatar` 为旧资料补齐默认 `student`，首次创建的资料同样使用此默认值。读取未知或历史空值时回退 `student`；写入始终校验固定 ID，非法 ID 返回422，不接受上传、外链或自定义图片。头像、昵称和简介在同一资料事务中保存；所有权沿用当前 Bearer 账号，不能指定其他用户。

独立数据库在启动新 API 前执行 `alembic upgrade head`，本地开发入口自动升级。旧客户端不提交头像时保留已有选择；新客户端遇到不支持头像的旧后端不能提示头像保存成功，应配套升级。降级至 `0016_article_feed` 会丢失头像选择，昵称、简介与兴趣保留；恢复需重新选择头像或还原备份。

专项回归：`pytest tests/test_profiles.py tests/test_migrations.py --local-postgres`，需安装后端 `local-db` 依赖组；覆盖旧资料迁移/降级保留、默认头像、非法值及多会话账号隔离。
