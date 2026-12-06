# 公开内容推荐

选择 explore 且允许使用非空兴趣时，降低兴趣权重，并在有候选时按“两条兴趣相关、一条拓展发现”交错展示；任一组不足时用另一组补齐。匿名、关闭个性化或关闭兴趣使用时不使用该兴趣分组。各组仍按确定性排名排序，分页取同一交错序列的切片。

`GET /recommendations?kind=all&limit=10&offset=0`；kind可为activity，limit1—50，offset0—10000。匿名返回通用候选；提供Bearer时必须有效，否则401。可选latitude/longitude必须成对、有效，仅本轮排序，不写业务表；与附近查询相同，GET 参数可能进入访问日志，部署侧应限制日志访问与保留。

响应包含items、next_offset、mode（general/personalized）、degraded及notice。条目包含稳定id、kind（article/activity）、title、excerpt、来源、活动当前状态/日期/地点、reasons、classification（agent/general）、classification_job_id和兴趣证据。活动跳统一详情；文章打开安全HTTP(S)原文。默认排序：已允许兴趣匹配、明确身份文本、请求位置距离、原文发布/获取时间、UUID；explore降低兴趣权重。分页并非快照，客户端按ID去重。取消、延期未定、下架、已结束活动及过远未来活动不正常推荐；旧普通内容按14天窗口，活动预览30天，不伪造时刻/资格。关闭个性化或数据开关时不使用对应属性；身份仅按原文提及提供相关性提示，不据此认证或拒绝参加资格，未填写身份不推断。

请求不调用模型。独立worker复用 #101 的模型HTTP、持久任务、租约、额度和失败诊断，生成带连续原文摘录的固定兴趣分类；不使用用户私有数据、不扣聊天额度。正文/标题指纹改变后旧分类失效；标签ID及原文证据验证失败不发布，回退明确标记的通用候选。历史volunteer ID对应“课程旁听”，并非志愿服务。没有真实个性化结果时不混入演示推荐。
