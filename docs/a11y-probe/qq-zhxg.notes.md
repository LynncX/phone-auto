# QQ 小程序「中南大学智慧学工」a11y 采样笔记

- 采样时间: 2026-12-02 21:05
- Activity: com.tencent.mobileqq/com.tencent.luggage.wxa.standalone_open_runtime.container.WxaContainerMultiTaskActivity0（QQ 小程序 = luggage/WXA 独立运行时，仍挂在 QQ 包名下）
- 数据: qq-zhxg.xml（62KB，172 节点，51 个带文字节点）

## 能拿到什么
- WebView 页面内文本大量可读：公告（"温馨提示：当前系统刚上线…"，含标题+正文重复两份，疑似 DOM 两层）、通知标题（"【智慧学工·平安打卡】谢林聪同学，今日校内住宿打卡即将截止"）、个人姓名可读
- 结构化组件：日程表（星期/日期网格、"12月"、"暂无日程"、"更多日程"）、"服务大厅"入口、底部"首页"Tab
- 通知/公告的资源 id 是内部文件名样式的字符串（如 `20260901111609046dT`、`tz.f53d294d`），可作为条目定位锚点

## 局限
- 图标类入口（服务大厅各服务的 icon+文字卡片）部分文字可读，但纯图标项依旧不可见
- 无实时事件流；页面为快照，需重新进入场景再 dump
