# UI 检测模型对比测试（deki vs ScreenParser）

- 时间: 2026-12-02 22:46  环境: /mnt/dataDisk/0-ai-research pixi（ultralytics 8.4.225, torch 2.12 CPU）
- 模型: models/deki/best.pt（31.9MB, 4 类）· models/screenparser/best.pt（146MB, 55 类）
- 参数: conf=0.25, 单张 CPU 推理约数秒

## 检出数量（conf=0.25）

| 截图 | deki | ScreenParser |
|---|---|---|
| qq-zhxg-hall2-view.jpg（智慧学工服务大厅） | 88 | 3 |
| qq-daka-after-view.jpg（平安打卡） | 37 | 2 |
| wechat-main-view.jpg（微信主界面） | 95 | 6 |

- 原始数据: 本目录下 `<截图名>.<模型>.json`（全部框的 cls/conf/xyxy 坐标）与 `<截图名>.<模型>.jpg`（标注可视化图）。
- deki 专训移动 UI（View/ImageView/Text/Line 四类），在手机截面上检出密集，能框出 a11y 树里不可见的纯图标（ImageView），与 uiautomator dump 强互补。
- ScreenParser 训练数据为网页截图（ScreenParse 数据集），对手机 App/小程序画面泛化差，检出极少；更适合后续测融合门户等网页场景。

## 稳定性测试（2026-12-02 22:59）
- 同一张图（服务大厅）各连跑 5 次：两模型每轮检出数完全一致（deki 88×5，ScreenParser 3×5），全部框的类别/坐标（0.1px 精度）/置信度逐位相同，坐标抖动 0.0px。
- 结论: CPU 推理确定性输出，单图多次调用无波动；波动只会来自输入差异（截图分辨率、压缩质量），模型本身可视为稳定函数。

## android_ui_detection_yolov8 补测（2026-12-02）
- 模型: models/android_ui_detection_yolov8/best.pt（5.9MB，yasirfaizahmed/android_ui_detection_yolov8，21 类：Icon/Image/Text/TextButton/Card/CheckBox/EditText/Bottom_Navigation/Toolbar/Modal 等）
- 检出数（conf=0.25）: 服务大厅 41 · 平安打卡 25 · 微信主界面 39
- 原始数据: 同目录 `<截图名>.androidv8.json` / `.jpg`
- 定位: 介于两者之间——比 deki 分类细（有 Icon/TextButton/控件类型语义），比 ScreenParser 对移动端适应好；类别粒度对"图标语义"目标最有价值，精度待可视化图人工核查。

## advnt-screen-parser-v5 补测（2026-12-02）
- 模型: models/advnt/best.pt（38.8MB YOLO11 + 77MB onnx，AGPL-3.0，99 类）
- 类别全部是 iOS 社交 App 专用语义（ig_like / ig_comment / ig_home_tab 等 Instagram/Twitter 图标），icons.json 证实训练域为 iOS 社交 UI
- 检出数（conf=0.25）: 服务大厅 0 · 平安打卡 1 · 微信主界面 2 —— 对安卓中文 App 完全失效，域外泛化为零
- 原始数据: 同目录 `<截图名>.advnt.json` / `.jpg`（近空白）
- 结论: 排除。对目标场景（Android 中文 App/WebView）无使用价值。
