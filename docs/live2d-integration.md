# Live2D 桌面渲染器

项目现在提供一个独立的 Live2D WebView2 渲染器。Tk 精灵仍然是默认渲染器，Live2D 只在显式开启并且模型文件完整时启用。

## 运行方式

1. 安装依赖

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. 准备外部资源目录

   ```text
   resources/live2d/model/model.model3.json
   resources/live2d/model/*.moc3
   resources/live2d/model/*.physics3.json
   resources/live2d/model/*.pose3.json
   resources/live2d/model/**/*.motion3.json
   resources/live2d/model/**/*.png
   resources/live2d/vendor/pixi.min.js
   resources/live2d/vendor/live2d.min.js
   resources/live2d/vendor/live2dcubismcore.min.js
   resources/live2d/vendor/index.min.js
   ```

   `model.model3.json` 的文件引用必须使用相对路径。模型素材和 Cubism SDK 由使用者自行下载并确认授权，仓库不包含第三方二进制或角色素材。

3. 启动 Live2D 模式

   ```powershell
   .\.venv\Scripts\python.exe main.py --live2d
   ```

   也可以通过环境变量指定模型目录

   ```powershell
   $env:OGURI_LIVE2D_MODEL_DIR = 'D:\Models\Oguri'
   $env:OGURI_LIVE2D_VENDOR_DIR = 'D:\Models\CubismWebRuntime'
   .\.venv\Scripts\python.exe main.py --live2d
   ```

启动后也可以在管理面板的「设置 → 渲染器」中切换 Tk / Live2D。面板会检查
`model3.json` 引用的 moc3、纹理、物理、姿态和动作文件，并列出缺少的文件。
切换操作在 Tk 主线程执行，Live2D 子进程异常退出时会自动恢复普通桌宠。

## 行为映射

Tk 的 `stay`、`touch`、`talk`、`eat`、`sleep`、`think`、`happy` 和 `error` 会映射到 Live2D 的动作命令。Live2D 页面负责待机循环、点击交互和气泡显示，Python 仍负责 Agent、对话、记忆、技能、权限和持久化。

## 回退策略

- 缺少模型文件时继续使用 Tk 渲染器
- WebView2 或 pywebview 启动失败时继续使用 Tk 渲染器
- 页面检测到 WebGL 不可用时显示错误状态并保留 Tk 渲染器
- Live2D 窗口退出时不会影响 Agent 主进程

当前内嵌聊天浏览器禁用了 WebGL，这不代表桌面 WebView2 的能力。正式集成应在 Windows WebView2 窗口中验证硬件加速。

## 打包

`main.spec` 会打包管理面板和 Live2D 页面，但不会打包模型或 Cubism SDK。
发布版切换 Live2D 时会复用 `main.exe --live2d-host` 启动 WebView2 子进程，
因此不需要额外的 Python 环境。模型和 SDK 仍应放在可访问的外部目录，或通过
`OGURI_LIVE2D_MODEL_DIR`、`OGURI_LIVE2D_VENDOR_DIR` 指定。
