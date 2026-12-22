<div align="center">

<img src="ui_references/00_%E9%81%81%E8%A8%80APP%E5%9B%BE%E6%A0%87_icon.png" width="128" alt="遁言 Dunyan App Icon" />

# 遁言（Dunyan）v2.0

**零依赖离线国风隐写加密桌面应用**  
*Zero-Dependency Offline Classical Chinese Steganographic Cryptography Desktop App*

[English](./README.md) · **简体中文**

[![GitHub Stars](https://img.shields.io/github/stars/Zq1641/dunyan?style=flat-square&color=B83B2A)](https://github.com/Zq1641/dunyan/stargazers)
[![Latest Release](https://img.shields.io/github/v/release/Zq1641/dunyan?style=flat-square&color=A88B59)](https://github.com/Zq1641/dunyan/releases/tag/v2.0.0)
[![License: MIT](https://img.shields.io/badge/license-MIT-2E7D47?style=flat-square)](./LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20external-1E1C1A?style=flat-square)](#-项目目录结构)
[![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-555?style=flat-square)](https://github.com/Zq1641/dunyan/releases/tag/v2.0.0)

[下载 v2.0.0 安装包 (Releases)](https://github.com/Zq1641/dunyan/releases/tag/v2.0.0) · [参与公开破译挑战](#-公开破译挑战public-cryptanalysis--ai-cracking-challenge) · [界面预览](#-界面预览)

</div>

---

**遁言（Dunyan）** 是一款完全离线、零第三方依赖、极致轻量的跨平台点对点桌面加密隐写软件。

表面上，它是一个新中式宣纸风的传统八字命理排盘应用；底层则是严格遵循 **RFC 7748 / RFC 7914 / RFC 5869 / RFC 8439** 现代密码学标准构建的混合隐写加密引擎——将最多 100 个英文可见 ASCII 字符，经**双层混合密钥体系（`Scrypt` 干支八宫高熵口令 + 每条消息一次性 `X25519` 临时椭圆曲线协商）**与 **ChaCha20-Poly1305 认证加密** 后，通过**八宫 4096 词动态洗牌与严格均匀跳频路由（每宫均等 12.5%）**，无损藏匿进一篇与明文**零语义关联**的纯汉字命理批注之中。

哪怕全文在公网明文传输、被中间人完整截获、甚至将本项目 **100% 开源代码、词表、接收方公开印信全部交给当今最强的大语言模型或算力集群**，在同时缺少**接收方硬件封存私钥**与**高熵名讳暗号**的前提下，**没有任何人、也没有任何 AI 能够解密或还原出哪怕一个字符**。

---

## 🎯 公开破译挑战（Public Cryptanalysis & AI Cracking Challenge）

开源的最佳检验方式，就是直面真实密码分析与 AI 推理的极限挑战。

下方是由作者使用 **遁言（Dunyan）v2.0.0** 在 **100% 纯本地离线模式** 下生成的真实密文（内含一段原始英文 ASCII 明文，已通过本地无损自检）。  
欢迎全世界密码学研究者、安全极客、以及各类顶级 AI / AGI 模型爱好者前来尝试破译——你可以自由使用本仓库全部开源代码、[4096 词表](./dunyan_core/lexicon_8palaces.json)、任何统计工具、任意大语言模型或算力集群：

```text
【命局】观此造之象，柄然与政骋共映，又见谋固、货敛之势。观此造之象，朋散与儒精共映，又见疆然、疆振之势。观此造之象，明宽与肃润共映，又见桃婉、市相之势。再推其理，锐弘既显，则胃元渐起，其间墨博与砚荣互为表里。细察其局，兰双居前而泉发在后，兼逢悟达，亦主琴相。由是观之，殖溢不失其度，池照自有其序，复见祖顺，终归佩绻。大抵顺势而行，守正持中，久则自见分晓。
【时序】由是观之，政驰不失其度，略昭自有其序，复见策宏，终归骨捷。再推其理，文达既显，则悌扶渐起，其间渊慧与榜勋互为表里。由是观之，库沛不失其度，淡密自有其序，复见悟闻，终归胆宁。若逢此时，魁记可守，岁祥可进，纵有鸳温之变，亦得果正以承。若逢此时，腑朗可守，肺培可进，纵有略卓之变，亦得微化以承。然则流转之际，谨澄之机可期，康充之象亦明，更得荷映、敏洁同辅。凡此种种，宜静观其变，切莫急躁冒进。
【观象】再推其理，毅密既显，则孝敬渐起，其间聚畅与研幽互为表里。细察其局，旗升居前而钗相在后，兼逢榜幽，亦主宗洽。然则流转之际，盈延之机可期，墨耀之象亦明，更得颐清、芝绵同辅。然则流转之际，商溢之机可期，金绵之象亦明，更得怀澄、肺本同辅。然则流转之际，研醇之机可期，儒昌之象亦明，更得端澈、帛延同辅。然则流转之际，神和之机可期，甥睦之象亦明，更得璇凌、达弘同辅。若能谨言慎行，蓄力待时，日后自当渐佳。
【总诀】若逢此时，鸯映可守，血莹可进，纵有微展之变，亦得珠发以承。然则流转之际，魁澄之机可期，谨达之象亦明，更得坚宽、宾谊同辅。然则流转之际，鳌登之机可期，太泰之象亦明，更得筋畅、朋疏同辅。由是观之，疆立不失其度，客厚自有其序，复见胆本，终归筹隆。细察其局，柄盛居前而博达在后，兼逢敏峻，亦主华亨。更得娅敬以助。大抵顺势而行，守正持中，久则自见分晓。
```

> **如果你成功破译**：请将还原出的**原始英文明文**与你的**破译思路/方法**发送邮件至 **[zengqiang5@gmail.com](mailto:zengqiang5@gmail.com)**（或直接提交 [GitHub Issue](https://github.com/Zq1641/dunyan/issues)），经核实后作者将公开致谢并复盘！

---

## 🖼️ 界面预览

| 首页 · 观己与读人双入口 | 观己 · 八宫排盘隐写加密 | 读人 · 暗黑曜石阅后即焚防窥视窗 |
| :---: | :---: | :---: |
| <img src="ui_references/01_%E9%A6%96%E9%A1%B5_%E8%A7%82%E5%B7%B1%E8%AF%BB%E4%BA%BA.jpg" width="280" alt="首页观己读人" /> | <img src="ui_references/02_%E8%A7%82%E5%B7%B1_%E5%8A%A0%E5%AF%86%E5%8F%91%E9%80%81%E9%A1%B5.jpg" width="280" alt="观己加密发送页" /> | <img src="ui_references/03_%E8%AF%BB%E4%BA%BA_%E8%A7%A3%E5%AF%86%E9%98%85%E5%90%8E%E5%8D%B3%E7%84%9A%E9%A1%B5.jpg" width="280" alt="读人解密阅后即焚页" /> |

---

## v2.0.0 核心安全升级一览

| 维度 | 遁言（Dunyan）v2.0 硬核实现 | 为什么难以被攻破 / 解决了什么问题 |
| :--- | :--- | :--- |
| **混合非对称前向保密** | 纯标准库实现 **RFC 7748 `X25519`** + 硬件封存私钥 `.dunyan_identity.json` + 30 字纯汉字「命盘印信（`玄印·...`）」 | 彻底取代旧版 26.6-bit 静态设备码：每条消息现生成一次性临时公钥 `epk_A`（掩码混淆藏入词流），支持随时「轮换印信」销毁旧私钥，实现真正前向保密 |
| **八宫严格均匀跳频** | 8 宫 × 512 词 = 4096 唯一二字词海；彻底移除主宫 37.5% 偏置，**每宫严格 12.5% 均匀随机跳频** | 截获者无法再通过统计锚点词词频 0 成本反推所选宫位，八宫入口成为真正的隐藏随机因子 |
| **现代密码学底座** | `Scrypt (N=2^16, r=8, p=1, 64 MB)` + `HKDF-SHA256` + `ChaCha20-Poly1305 AEAD` | 符合 Kerckhoffs 原则：开源后依然具备数学级不可逆抗破解强度 |
| **随机长度模糊抖动** | 7-bit 紧凑 ASCII 打包 + 双档位填充 + **0~16 字节随机长度抖动**（短档 `89–104` 词；长档 `130–144` 词） | 打破固定 64/104 词统计指纹，同一明文重复加密每次产出长度与字面完全不同的批命文章 |
| **口令熵底线硬拦截** | 内置实时熵值评估 + CSPRNG 生成器（**133.5 bit** 字符口令 / **142.5 bit** 纯汉字口令），强制拦截弱口令 | 封死“人手输 `123456` / 常见姓名”这一密码学最大短板 |
| **终端工程三件套加固** | macOS 原生硬编码 **`NSWindowSharingNone` 防截屏** + 本地服务 **256-bit 随机 Session Token** + **隐私标记 & 30 秒自动清零剪贴板** | 阻断后台静默截屏、同机恶意进程越权调用本地 API 与剪贴板历史工具泄露 |
| **100% 纯离线零联网** | 默认内置纯本地古风编织引擎，**零网络请求、零云端同步、零遥测、零 API Key** | 从根源杜绝云端日志、服务器脱库、网络抓包与第三方接口泄露 |

---

## 系统架构与 v2.0 加密流水线

```mermaid
flowchart TD
    A["明文输入 (<=100 可见英文 ASCII)"] --> B["7-bit 打包 + 双档位 + 0~16B 随机模糊抖动"]
    K1["高熵名讳暗号 (强制 >=52 bit, 推荐 133~142 bit)"] --> KDF["Scrypt (N=2^16, 64MB) + 四柱干支/八宫入口/接收方 X25519 公钥复合盐"]
    K2["离线节气四柱八字 + 八宫随机入口 + 接收方 30 字纯汉字印信"] --> KDF
    KDF -->|"K_ctx / K_route / K_perm / K_hdr"| EPH["每条消息生成一次性临时 X25519 密钥对 (esk_A, epk_A)"]
    EPH -->|"ECDH(esk_A, pk_B)"| HKDF["HKDF-SHA256(K_ctx || ss) -> K_enc + Nonce"]
    B --> ENC["ChaCha20-Poly1305 AEAD + AAD 全因子认证"]
    HKDF --> ENC
    ENC -->|"K_hdr 掩码混淆 epk_A 与包长 -> 切分 9-bit 块"| MAP["八宫均匀跳频 (每宫 12.5%) + Fisher-Yates 动态洗牌"]
    MAP --> WEAVE["纯本地离线古风编织器 (默认零联网) / 可选 LLM 零明文润色"]
    WEAVE --> CHECK["发送前强制本地 100% 无损对齐/试解自检"]
    CHECK --> OUT["输出纯汉字命理批注 (89~104 词 / 130~144 词)"]
```

---

## 快速开始（Quick Start）

### 方式一：直接安装桌面版（推荐）
- **macOS**：前往 [GitHub Releases](https://github.com/Zq1641/dunyan/releases/tag/v2.0.0) 下载 `Dunyan-v2.0.0-macOS.dmg`，双击打开后将 **遁言.app** 拖入右侧 **Applications** 文件夹即可（原生硬编码全窗口防截屏）。
- **Windows**：下载解压 `Dunyan-v2.0.0-Windows.zip`，运行 `一键安装遁言.bat`（或便携启动脚本）。
- **Linux**：下载解压 `Dunyan-v2.0.0-Linux.tar.gz`，运行 `./install.sh`。

### 方式二：从源码直接离线运行（仅需 Python 3.10+，0 第三方依赖）
```bash
git clone https://github.com/Zq1641/dunyan.git
cd dunyan
python3 run_dunyan.py
```

### 运行完整安全与发布门禁测试
```bash
python3 tests/test_dunyan_core.py
python3 tests/test_dunyan_app_e2e.py
python3 tests/test_release_gate.py
```

---

## 诚实的安全边界（Threat Model）

1. **v2.0 协议升级说明**：v2.0.0 引入 X25519 非对称协商、八宫严格均匀跳频及随机长度抖动，**不兼容 v1.0.0 旧版密文与 12 字旧道号**；请收发双方同步升级至 v2.0.0 并交换新版 30 字「`玄印·...`」纯汉字印信。
2. **双核心秘密因子**：
   - **接收方本机私钥**（硬件特征 AEAD 封存于 `.dunyan_identity.json`，不可导出）：保护即使高熵口令未来泄露或被社工套取，中间人依然无法解密。点击设置中的「轮换印信」可立即销毁旧私钥实现前向保密。
   - **高熵名讳暗号**（强制拦截弱口令，建议使用内置「随机符 133.5 bit」或「随机字 142.5 bit」）：防止未来量子算力或极端情况下设备私钥失守时的直接破解。
3. **客户端阅后即焚边界**：单机 SQLite 阅后即焚用于防误看与防常规重放，配合 macOS 原生 `NSWindowSharingNone` 防截屏；但若接收方使用外部相机拍屏或提前备份本地数据库文件，软件层无法物理拦截。
4. **隐私隔离**：`.gitignore` 已严格屏蔽 `.dunyan_config.json`、`.dunyan_identity.json` 与 `.dunyan_burned.sqlite3`，切勿手动提交本机密钥或数据库文件。

---

## 项目目录结构

```text
.
├── dunyan_core/
│   ├── cipher_primitives.py  # Scrypt (RFC 7914) + HKDF-SHA256 + ChaCha20-Poly1305 (RFC 8439) + X25519 (RFC 7748) + 随机长度模糊打包
│   ├── ganzhi_vault.py       # 干支五行/地支刑冲盐 + 混合 X25519 + 八宫严格均匀跳频编解码引擎
│   ├── bazi.py               # 离线天文节气四柱八字历法引擎（UTC+8）
│   ├── device.py             # 本机硬件封存 X25519 密钥库 + 30 字纯汉字「玄印」公私钥编码器
│   ├── name_generator.py     # OS CSPRNG 高熵名讳生成器（133.5/142.5 bit）与口令熵底线拦截器
│   ├── burn_store.py         # 本地 SQLite 原子阅后即焚与 HMAC 指纹锁
│   ├── engine.py             # 观己（加密+自检）/ 读人（纯离线解码）核心调度器
│   ├── llm_weaver.py         # 可选多厂商零明文润色器（带撞词自愈修复）
│   └── lexicon_8palaces.json # 八宫 × 512 词 = 4096 唯一二字古风词海
├── dunyan_app/               # 本地 127.0.0.1 会话令牌鉴权服务与新中式三屏前端
├── build/macos/              # 原生 macOS Swift + Cocoa + 无痕 WKWebView + NSWindowSharingNone 桌面壳源码
├── tests/                    # 核心密码学、HTTP E2E 与全量发布门禁测试套件
└── run_dunyan.py             # 统一启动入口
```

---

## 作者与开源协议

- **作者**：ponydawu
- **联系邮箱**：zengqiang5@gmail.com
- **开源协议**：[MIT License](./LICENSE)
- **GitHub 仓库**：https://github.com/Zq1641/dunyan

---

<div align="center">

**如果你觉得这个“国风隐写 × 现代密码学”硬核小工具有意思，欢迎点亮右上角 ⭐ Star 支持！**

</div>
