# QQ 主界面 a11y 采样笔记

- 采样时间: 2026-12-02 20:56
- 包名/Activity: com.tencent.mobileqq / .activity.SplashActivity（QQ 主界面挂在 SplashActivity 下）
- 数据: qq-main.xml（uiautomator dump，94KB，249 节点）

## 能拿到什么
- 聊天列表完整内容：群名/联系人名（text）、最后一条消息预览、未读数（"74条未读"）、置顶/免打扰标记——多数在 content-desc 里以逗号拼接（如 `"2024级官方群new~, ,刘怡玮老师: [分享]…,14:53,置顶聊天"`）
- 底部 Tab 与功能入口：搜索、快捷入口、账户及设置（content-desc）
- 撤回消息、入群事件等系统消息文本
- resource-id 可用但 QQ 大量使用混淆短 id（如 `r7p`、`conversation_head`），跨版本不稳定，定位建议优先用 text/content-desc

## 局限
- 仅快照，无实时事件流；头像图片本身不可读（无 OCR）
