# 账号文章收藏

`/favorites/articles` 是独立于活动收藏的资源，不生成活动提醒。账户 Bearer 鉴权，不接受客户端 user_id；成功 no-store，401 会话失效，PUT 新增时目标不是当前可用公开文章返回404，422 输入无效，503 数据库未配置。DELETE 只删除本人收藏，即使未收藏也返回204，不暴露其他账号状态；已有不可用收藏重复 PUT 仍返回原条目。

- `PUT /favorites/articles/{target}`：幂等收藏当前有效公开文章（包括未拆分的 legacy 原文，不接受活动对象或 demo），200 返回文章收藏条目。
- `DELETE /favorites/articles/{target}`：幂等取消本人收藏，204。
- `GET /favorites/articles`：limit 默认20、1—50，offset 非负；按首次收藏时间与 UUID 倒序，返回 items、total、next_offset。
- `POST /favorites/articles/status`：请求 ids 最多100个，返回本人 saved_ids。

offset 分页不是数据库快照，并发增删可能移动边界；客户端按 UUID 去重，刷新重取第一页。本机移除已加载收藏后调整下一页偏移，其他设备修改则通过刷新恢复。

条目包含 id、saved_at、available、title、platform、source_name、source_url、published_at，及当前可用时的 excerpt、processing。原文存在时展示最新资料；清理/下架/转为活动后仅保留收藏时的标题与来源及发布时间，不保存正文/摘要副本，原文链接清空，标为不可用，可取消。退出不删除，注销清理。普通文章与独立活动即使来源相同也不共享收藏；公开文章列表及其处理结果不要求登录。
