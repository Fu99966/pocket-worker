# 口袋打工人 · Pocket Worker

把一片薄膜压力传感器放在手边。长按记一句话，松手得到原文和总结。轻点两下进入 Agent Room，再按住提问，就能看到几个模型怎样把一条建议改得更好用。

[观看功能演示 · 移远官方社区](https://forumschinese.quectel.com/t/topic/17617)　·　[开源中国造物广场](https://www.oschina.net/ai-creation/details/3037)　·　[硬件接线](#接线与上电)　·　[MIT 许可](LICENSE)

![口袋打工人，按住记想法，双击开个会](docs/cover.jpg)

> **先试文字版**。没有开发板也可以使用本机网页。完整语音版需要同一台 Mac 连接两块板。Mac 负责转写、组织模型调用和朗读。演示采用合成语音、按压示意和固件生成的屏幕画面，工作台回放真实模型结果，等待时间已压缩。

## 在 Mac 上启动

建议使用 Python 3.12。以下命令只在本机地址提供工作台。先拔下不打算接入的同型号开发板，避免串口自动识别到它。

```sh
git clone https://github.com/Fu99966/pocket-worker.git
cd pocket-worker
python3.12 -m venv .work/web-env
source .work/web-env/bin/activate
python -m pip install -r web/requirements.txt
python -B -m web.server --local
```

用浏览器打开 [本机工作台](http://127.0.0.1:8787/#desk)。关闭网页后服务仍会继续，终端中按 Control+C 停止。需要换端口时加 `--port 8788` 并在浏览器使用相同端口。双击仓库内的启动脚本会尝试启用局域网配对，首次体验建议用上面的本机命令。

**第一条笔记**　在 NOTE 输入「周五整理书桌，先把开发板收好，腾出地方拍视频」。检查原文与总结。若没有可用模型，可在另一终端的项目目录执行 `./model off`，笔记会保留本机摘录。关闭模型时无法进行讨论。

**第一次讨论**　选好可用模型后切到 Agent Room，输入「桌上都是开发板和数据线，给我几个收纳建议」。然后追问「只来得及做一件事，先做什么？」。普通笔记不会自动成为讨论内容。

![工作台按提案、评审、交付展示结果](docs/relay.jpg)

## 模型选择

默认尝试使用这台 Mac 上的 [Codex CLI](https://github.com/openai/codex) 和已有登录。若未登录，先在自己的终端运行 `codex login`。使用云模型需要网络及相应账号权限。也可选择已在电脑上运行的 Ollama，或可信的自定义文字适配器。

```sh
./model help
./model status
./model room status
```

| 想做什么 | 在仓库根目录运行 |
| --- | --- |
| 选择 Codex | `./model codex` |
| 选择本机已安装的 Ollama 模型 | `./model ollama qwen3:4b`，名称按 `ollama list` 调整 |
| 指定独立的评审模型 | `./model room review ollama qwen3:4b` |
| 让评审跟随主模型 | `./model room review default` |
| 接入自定义程序 | `./model command 我的助手 /绝对路径/可执行文件` |

默认三个席位都跟随主模型。要用不同模型，先选主模型，再分别设置 `propose`、`review` 和 `deliver`。换主模型后重新确认席位配置。讨论会带入同话题最近三轮成功问答。普通模式切换保留话题，开启新话题、更改模型配置或重启服务会隔离上下文。

接力由本机工作台组织，不要求另装 [Agent_room](https://github.com/Fu99966/Agent_room)。如果这台电脑还运行了原生 Agent_room，页面下方另有只读进度视图。讨论只生成文字，不会替用户对外发送消息或提交订单。

## 接线与上电

硬件为移远 UniKnect Gen1 Pro 双板套件，另配薄膜压力传感器和小屏。请按自己的硬件版本核对供电、接口和跳线。

| 部件 | 连接 | 用途 |
| --- | --- | --- |
| ST NUCLEO-F413ZH 白板 | ST-LINK 接 Mac | 手势、显示、串口和录音控制 |
| 移远 QADP-EC200U 黑板 | 按套件连接白板，J401 另用一根 USB 数据线接同一台 Mac | 保留原 AT 固件，MIC1 收音 |
| 薄膜压力传感器 | 经调理的模拟输出接 A1 / PC0，与白板共地 | 区分双击和长按。两脚裸片要先做分压或使用调理板 |
| 0.96 英寸 I²C OLED | 128 × 64，地址 0x3C，SCL 接 D15 / PB8，SDA 接 D14 / PB9 | 提示录音、处理状态及当前模式 |

上电后先松开压力片，给空载校准留约两秒。待机看右上角的 NOTE 或 ROOM。第一次轻点后会出现 1/2，第二次接触切换模式。**完全抬手，再单独长按**，等蓝灯常亮后对着黑板说话。松手时看「松开记录」或「松开讨论」确认去向。再次双击即可返回。

![第一次轻点后的 OLED 提示与当前模式](docs/double.jpg)

## 开启语音

在相同的 Python 环境里安装语音依赖。下面的模型安装命令会从 sherpa-onnx 的公开发布页下载中文 Paraformer 模型并校验摘要。

```sh
source .work/web-env/bin/activate
brew install libusb
python -m pip install -r web/voice-requirements.txt
python -m web.install_asr
python -B -m web.server --local
```

若之前已启动工作台，先停掉旧进程再启动。程序会尝试原有套件库和 Apple Silicon、Intel 的 Homebrew 路径。若库在其他位置，启动前指定 `export PW_LIBUSB="$(brew --prefix libusb)/lib/libusb-1.0.dylib"` 或替换为可信库的绝对路径。

- **没有蓝灯**　先看校准状态、白板串口和黑板是否开机。USB 线须支持数据传输，不能被其他串口程序占用。
- **录音后没结果**　检查 J401、libusb、语音依赖及 `.work/asr` 下的模型文件。先试网页文字输入，可以把模型问题和录音问题分开。
- **停录异常**　停止讲话，等待停录确认。一直无法确认时将黑板断电，再检查串口连接。临时文件清理未确认时，不进入正常转写流程。

## 编译固件

安装 [Arduino CLI](https://github.com/arduino/arduino-cli) 与 [STM32duino 2.11.0](https://github.com/stm32duino/Arduino_Core_STM32/releases/tag/2.11.0)，让 `arduino-cli` 在 PATH 中可用，或用 `ARDUINO_ROOT` 指向含 bin、data 和 sketchbook 的套件工具目录。

```sh
arduino-cli core list
bash build.sh
```

编译入口为 [pocket/pocket.ino](pocket/pocket.ino)，板型为 NUCLEO-F413ZH。脚本只编译并检查本项目的分段布局，在 `.work/build` 生成 `vectors.bin` 和 `code.bin`。**不要把连续 BIN 直接拖入 ST-LINK 磁盘。** 此项目保留了部分 Flash，向量段从 0x08000000 开始，代码段从 0x08020000 开始。写入前请确认目标板与存储布局，完整备份并校验原机内容。仓库不包含任何原板镜像或自动刷写脚本。

## 隐私和边界

- EC200U 生成临时 WAV。Mac 读到内存、等待清理确认，再本地转写。异常断电或清理失败仍可能留下黑板临时文件。录音与本地识别不需要 SIM。
- 使用外部模型时，笔记原文或当前问题、同话题上下文和前序回答会交给选定服务。请勿口述凭据。Mac 本地记录保存在 `~/Library/Application Support/PocketWorker/`。手机配对不提供笔记与讨论正文。
- 可选插件包括开售提醒和巡检。仓库不带真实票务快照、账户、推送令牌、个人记录或录音。启用蜂窝巡检需另行配置网络。
- 录音键和文字讨论只负责各自的工作流。蓝色 B1 的本机提醒、原生房间只读视图和插件彼此独立。

## 开发与离线测试

在仓库根目录和已激活的虚拟环境中运行。浏览器测试需要 Node.js、Playwright 和本机 Chrome。测试使用模拟设备、临时存储与隔离页面。

```sh
python -B -m unittest discover -s tests -p 'test_*.py'
mkdir -p .work
for f in tests/*.cpp; do
  clang++ -std=c++11 -Itests/fake -fsanitize=address,undefined "$f" -o .work/test-bin || exit 1
  .work/test-bin || exit 1
done
npm install --no-save --no-package-lock playwright
for f in tests/*_ui.cjs; do node "$f" || exit 1; done
```

[压力片固件](pocket/pressure.h) · [EC200U 录音控制](pocket/voice.h) · [USB 传输](web/ecvoice.py) · [本地识别](web/speech.py) · [模型接力](web/relay.py) · [工作台](web/static) · [验证范围](specs/010-pressure-workspace/tasks.md)

## 许可

原创代码与项目文档采用 [MIT License](LICENSE)。[OLED 字形子集](pocket/glyphs.h) 源自 GNU Unifont，单独遵循 [SIL Open Font License 1.1](pocket/OFL-Pocket-UI.txt)。公开 CA 证书、第三方工具、模型和服务保留各自的权利与使用条款。
