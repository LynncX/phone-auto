# AutoX 项目调研报告

> 调研对象：`references/AutoX`（本地代码副本，aiselp/AutoX v7，fork 自 hyb1996/Auto.js 4.1）
> 结论先行：**有价值，但不建议替代现有 PC 方案；适合作为"手机端独立兜底运行器"接入，成本中等。**

---

## 1. AutoX 是什么

- **定位**：Android 平台上基于**无障碍服务**的 JavaScript 运行环境 + 开发 IDE（README.md「简介」节）。脚本在手机端本地跑，不需要 root（依赖无障碍服务权限即可）。
- **运行环境**：安装 APK（`arm64-v8a` 或精简版 `mini-arm64-v8a`，README「APK版本说明」）。Release 下载即用，也可本地编译（README 给出 gradle 命令）。
- **权限**：无障碍服务（控件操作）、屏幕录制权限（截图，见 `ScreenCaptureManager.kt`）、悬浮窗权限（悬浮窗运行/录制）。全部是 Android 常规授权，无需 root。
- **版本与活跃度**：`project-versions.json`：v7.2.5，minSdk 27（Android 8.1+），target 35（Android 15）。**最近提交 2026-11-29「更新设置页面 (#238)」——维护非常活跃**（CHANGELOG.md 持续更新）。
- **PC 端配套**：VS Code 插件（README「pc端开发[VS Code 插件]」），可从 PC 推送/调试脚本，但运行不依赖 PC。

## 2. 核心能力（代码证据）

### 2.1 控件查找/点击（selector，无障碍）
`automator/src/main/java/com/stardust/automator/UiGlobalSelector.kt`（行 29–124+）提供链式 selector：

```js
// id/text/desc 的 equals/Contains/StartsWith/EndsWith/Matches(正则) 全套
id("entry").text("签到").click();
descMatches(/打卡.*/).findOne(5000).click();
className("android.widget.Button").clickable(true).findOne().click();
```

还支持 `drawingOrder`、`bounds` 等条件与 `UiSelector` 组合；点击走无障碍 ACTION_CLICK/ACTION_CLICK 之外也支持坐标点击（`press`/`click(x,y)` 需 Android 7+ 无障碍手势）。

### 2.2 截图与找图
- 截图：`autojs/.../core/image/capture/ScreenCaptureManager.kt`（MediaProjection），脚本 API `requestScreenCapture()` / `captureScreen()`。
- 找图：OpenCV `matchTemplate` 封装——`core/image/TemplateMatching.java`、`ImageWrapper.java`、`ColorFinder.java`（多点找色）。
- 这与我们现在 PC 端 cv2 做的事**同类**，稳定上限相同；差异仅在运行位置。

### 2.3 OCR（重要加分项）
内置两套 OCR：`runtime/api/GoogleMLKit.kt` 与 `runtime/api/Paddle.kt`，另有 `paddleocr/` 模块（jni 本地推理）。可以对**截图上的文字直接 OCR 并返回坐标**，然后 `click(x, y)`。

### 2.4 其他
悬浮窗运行/录制（README 特性节）、定时任务（`ScriptEngineService.kt` 可开机/定时跑脚本）、打包成独立 APK（`inrt/` 模板工程，脚本可编译成免 IDE 的 app）。

## 3. 手机端独立运行与部署

- **能**。装 APK → 开无障碍服务 → 导入脚本即可完全离线运行；可用 `inrt/` 把打卡脚本打包成独立 APK，或用自带定时任务每天自动跑。
- 部署方式：adb 装 APK（一次性），之后脚本可用 VS Code 插件推送或直接放手机存储。
- 脚本语言是 **Rhino JS**（`rhino/` 模块），非 Python——我们的 a11y dump/模板逻辑需要移植。

## 4. 对我们痛点的针对性评估

| 痛点 | AutoX 是否解决 | 方式 |
|---|---|---|
| 无标注控件（无 text/desc） | **部分解决**：selector 仍是 a11y 树，无标注控件照样找不到；但 **OCR（MLKit/Paddle）可对像素文字定位**，比灰度模板匹配鲁棒得多（字体渲染差异容忍度高）。QQ 小程序卡片文字「平安打卡」是渲染像素，OCR 正好命中 |
| 模板匹配不稳定 | 部分：找图 API 与 cv2 同源，不会更稳；但「OCR 文字定位 + 坐标点击」可作为替代路径，配合 `bounds` selector 过滤误命中 |
| 依赖 PC 连线 | **彻底解决**：手机本地跑，定时任务每天自动打卡，PC 可关机 |

## 5. 能力边界 / 限制

- **小程序/WebView**：QQ 小程序是 X5 WebView，a11y 树通常可见（我们现在 uiautomator dump 也能看到部分节点），但 AutoX 无原生 WebView 内部 DOM 访问；无标注控件仍要靠 OCR/找图/坐标。
- **Android 手势类点击**（`click(x,y)`）需 Android 7+；本机 target 环境 OK。
- **非 root 限制**：不能强制停止其他 app 的深层操作、不能后台无感截屏（MediaProjection 首次要弹授权，可能有"录屏提示条"）。
- **协议**：GPL-V2（README），自用无碍。
- **JS 生态**：需移植现有 Python 逻辑；VS Code 插件调试体验一般。
- **已知遗留问题**：CHANGELOG 顶部注「模板不是最新，最新接口打包出来无法使用」——打包独立 APK 功能有坑。

## 6. 结论与接入成本

**结论：值得接入，作为"脱离 PC 的手机端定时兜底"，而不是替换现有调试链路。**

- 现有 PC 方案（adb+a11y+YOLO）保留作为开发/调试和模板/OCR 样本产出。
- 接入路径（成本：1~2 天）：
  1. adb 安装 AutoX APK，开无障碍 + 录屏权限；
  2. 把现有打卡流程移植为 JS：`app.launch("com.tencent.mobileqq")` → selector 找小程序 → 无标注处用 `ocr`（Paddle/MLKit）定位「平安打卡」「立即打卡」→ 点击；
  3. 用 AutoX 定时任务（或打包独立 APK）每天早上自动执行，失败时通知（AutoX 有通知/网络 API 可回传 PC）。
- 风险：QQ 小程序 WebView a11y 树深度依赖腾讯实现，AutoX 并不比 dump 更强——真正的新增量是 **OCR 定位** 和 **独立定时运行** 两点。

### 主要证据文件
- `README.md`（简介/特性/部署/APK 版本）
- `project-versions.json`（v7.2.5，minSdk 27，target 35）
- `automator/src/main/java/com/stardust/automator/UiGlobalSelector.kt:29-124`（selector API）
- `autojs/.../core/image/TemplateMatching.java`、`capture/ScreenCaptureManager.kt`（截图找图）
- `autojs/.../runtime/api/Paddle.kt`、`GoogleMLKit.kt` + `paddleocr/`（内置 OCR）
- `CHANGELOG.md`（活跃维护，2026-11 仍有提交）
