# 微信主界面 a11y 采样笔记

- 采样时间: 2026-12-02 21:21
- Activity: com.tencent.mm/.ui.LauncherUI；搜索页同样为空
- 文件: wechat-main.xml(空树) wechat-main-view.jpg(截图)

## 关键发现（与 QQ 相反）
- uiautomator dump 返回**空树**（仅 1 个 bounds=[0,0][0,0] 的根节点，package=com.tencent.mm）
- 主界面、搜索页（独立 Activity）均为空；dumpsys accessibility 显示微信注册了 8 个 a11y client，但对外不暴露节点 → 微信主客户端对 a11y 框架"不可读"（疑似有意屏蔽/自定义渲染）
- 兜底: 截图 + 视觉定位坐标可完成全部操作（本次已验证: 截图定位搜索按钮 (866,196) 点击成功进入搜索页）；信息提取则需 OCR（未测）
- 参考坐标(1080x2400): 搜索 (866,196)，微信(21)标题栏下方列表项每行 ~234px
