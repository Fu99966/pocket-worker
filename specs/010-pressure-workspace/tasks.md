# 验收与复现

- [x] 长按录音、松手转写、双击切换和保持第二下不开麦。见 tests/pressure_workspace.cpp、tests/pressure_edges.cpp。
- [x] 确认语音传输以及临时文件清理，覆盖 USB 库绝对路径、失效和备用路径。见 tests/test_ecvoice.py、tests/voice.cpp。
- [x] 笔记、讨论、重试和话题隔离。见 tests/test_workspace.py、tests/test_relay.py、tests/workspace_ui.cjs。
- [x] 从发布目录执行 Python、C++ 和浏览器隔离测试并编译固件。复现命令见 README。仅构建，未对设备写入。

实机联调曾分别完成 NOTE 记录、ROOM 录音接力和双击切换。新加入的 USB 加载逻辑已在本机加载原工具链动态库，Homebrew 目录通过模拟验证，尚未在另一台电脑上接板复测。演示使用隔离样例，模型实际生成结果，操作动画不作为真人测试依据。
