# 更新日志

版本号写在仓库根 `VERSION` 文件的第一行，形如 `v2.340`。
补丁版本用字母后缀：`v2.340a` → `v2.340b`（同一版本的连续修订）。

**发版流程**（三步，缺一不可）：

1. 改 `VERSION` 文件（只改这一处，代码里不写死版本号）
2. `git commit`，**提交标题必须以版本号开头**，例：`v2.341 修 xxx`
   （`quant_terminal/version.py` 在没有 tag 时会从提交标题里抠版本号作兜底）
3. `git tag -a v2.341 -m "..."` 然后 `git push origin main` + `git push origin refs/tags/v2.341`

终端里的「检查更新」会 `git ls-remote` 读远端最大的版本 tag，
比本地 `VERSION` 大就提示有新版本，「更新版本」按钮执行 `git pull --ff-only origin main`。

---

---

---

# v2.457 — 2026-12-09

## 这次解决什么

两件事，都来自用户 m29024 对「竞价打板 / 竞价选股」列表的实测反馈。

### ① 「20 日内无涨停」改成硬门槛 —— 这些票根本不该出现在列表里

用户原话：「那怎样的票就不应该出现在列表中啊？不是单纯淘汰掉它们就行了」。
以前这条只是 `classify()` 里的一条**淘汰原因**，票照样进列表、只是标成「观察」，
用户看到的表里就混着一堆 20 天内一次涨停都没有的票。

现在改成 `hard_gate()` / `hard_gate2()` 的**第五 / 第六道硬闸**：真扫描时它们
直接进不了 `sample`，压根不会出现在列表里。

- `auction_scan.hard_gate()` 新增 `if not r.get('limitup_20'): miss.append('20日内无涨停')`
- `auction2_scan.hard_gate2()` 同样新增第 6 道
- **读旧缓存**这条路不经过 `scan()`，所以 `server._rejudge_old_auction_rows()`
  在重判之后补筛一遍，把历史缓存里那批票也摘掉。
  - 只筛 `limitup_20` 这一条：其余几道闸当初扫描时已生效，这里重跑会把
    `auct_amt_yday=None` 之类的旧行误删。
  - 判据用 `is False` 而不是 `not`：补算失败（本地 K 线不足 21 根）时字段是
    `None`，那种情况**保留**该行，不凭空把票删掉。

**🔴 顺带发现一个老 bug**：`limitup_20` 在 `evaluate_one()` 里早就算好了，但
`to_scan_rows()` **从来没下发过** ⇒ 631 行历史归档里它全是 `None`。改成硬门槛后
必须补下发，同时 `backfill_prev_fields()` 增加补算 `had_limit_up(hist)`。

实测：19 个打板归档 + 3 个选股归档共 641 行 → **拦掉 87 → 保留 554**。
被拦的 87 行原类型：首板 79 + 反包 8。

### ② 新增「反包」类型（绿色）

用户原话：「奥普光电这种票，选出来的前一天是阴线，但是是缩量的阴线，所以没有被
判定为弱转强，但它也可以有专门的类型『反包』」，并明确「反包的缩量不按量比判，
只判昨量＜前天的量即可」，「昨阴线把昨日没涨停本来就包含在内了，所以代码只要
昨阴线就行了」，「这个类型表头『反包』用绿色渲染，后续我观察其胜率」。

- 判据：`prev_yin`（昨阴线）**且** `prev_dn_vol`（昨量 < 前日量）。严格 `<`，
  刻意不是 `prev_up_vol` 取反 —— 取反会把「昨量 == 前日量」也算进缩量。
- 优先级：**弱转强 > 反包 > 首板**（连板 `lianban_y>=1` 最高）。与弱转强天然
  互斥（一个要放量、一个要缩量）。
- 只标类型，**不影响买卖判定**（用户明确）。

**🔴 修掉一个自相矛盾**：旧缓存里 `prev_up_vol` 是当初扫描时写死的、`prev_dn_vol`
是这次从**当前**本地 K 线补算的，而 v2.453「数据修复」按前复权重写过 CSV 导致成交量
口径变化 ⇒ 出现 3 行「缩量=True 且 放量=True」（000410 沈阳机床 / 002165 红宝丽 /
600567 山鹰国际）。两个字段判的是同一对量，必须取自同一份 `hist`，改成**成对重算**。
修后复核：`both(up&dn)=0  up_only=300  dn_only=341`。

**🔴 修掉一个浮窗吞字**：类型浮窗里写的是 `缩量(昨量<前日量)`，裸 `<` 被浏览器当成
标签起始，后面的字被吞掉。改用全角「＜」。

实测保留 554 行的类型分布：首板 317(57.2%) / 一进二 135(24.4%) / **反包 46(8.3%)** /
二进三 32 / 三进四 15 / 弱转强 7 / 五进六 1 / 六进七 1。
奥普光电 002338 已按预期判为「反包」。

## 改了什么

| 文件 | 改动 |
|---|---|
| `quant_terminal/auction_scan.py` | `evaluate_one` 增 `prev_dn_vol`；`hard_gate` 第五道；`type_text` 加反包分支（打板/选股共用，改一处两边生效）；`scan` 的 `hdrop` 加 `zt20`；`backfill_prev_fields` 补 `limitup_20` + 放量/缩量成对重算；`to_scan_rows` 下发 `prev_dn_vol` / `limitup_20`；`RULE_VER` → `v457` |
| `quant_terminal/auction2_scan.py` | `RULE_VER` → `v457`；`hard_gate2` 第六道；`scan2` 的 `hdrop` 加 `zt20`；**补无后缀别名** `backfill_prev_fields` / `judge_verdicts`（v2.449 只定义了带 `2` 后缀的版本，`server.py` 重判链路调的是无后缀名，AttributeError 被 except 吞掉 ⇒ 竞价选股旧缓存从来没被重判过） |
| `quant_terminal/server.py` | `_rejudge_old_auction_rows` 补「20 日无涨停」硬筛 |
| `quant_terminal/terminal.html` | 类型列新增「反包」绿色档；类型表头 `title` 与浮窗加判据说明；浮窗裸 `<` 改全角 |

## 验证

- 单测 52/52 通过（hard_gate 五道 / hard_gate2 六道 / 闭区间边界 / 昨竞价额严格 `>` /
  `type_text` 22 种组合 / up-dn 严格性 / 无后缀别名 / `to_scan_rows` 下发 / backfill 补算）
- `py_compile` 三个 py 全过；`_chk286.py` = `script blocks 24 / failed 0`
- 线上实测（重启 8799 后）：打板 `limitup_20` True=42 **False=0**、选股 True=5 **False=0**
  ⇒ 硬门槛已生效；`up&dn` 矛盾行 0
- 浏览器实测：「反包」字样渲染为 `rgb(0, 224, 112)`（`--green`），
  打板 002338 奥普光电、选股 600641 先导基电 均正确显示
- 归档回归：打板 19 个归档文件 sha256 变化数 = 0

---

# v2.456 — 2026-12-09

## 这次解决什么

两件事，都来自对 17 天（11-13~12-07）竞价打板/竞价选股历史数据的统计复核。

### ① 乖离率染色按实测胜率重定档

旧的分档（`<-15 红 / -15~-5 金 / -5~0 淡黄 / 0~15 灰 / >=15 淡黄`）是拍脑袋定的，
跟实测**完全不对齐**。按 17 天「仅可买 276 只、今开买→次开卖」重新排：

| 乖离率 | 样本 | 胜率 | 均收益 | 新颜色 |
|---|---|---|---|---|
| ≥25% | 32 | **65.6%** | **+2.03%** | 红（最好） |
| 0~5% | 46 | 58.7% | +0.59% | 橙 |
| <0% | 81 | 58.0% | +0.92% | 金 |
| 15~25% | 24 | 37.5% | +0.83% | 淡黄 |
| **5~15%** | 93 | **31.2%** | **−3.11%** | **灰（死亡带）** |

关键发现：**5~15% 是唯一负收益档**，93 只样本、胜率只有 31.2%，可信度已经够高。
旧分档把 0~15% 整段涂灰、把 ≥15% 涂淡黄，等于把最好的档和最差的档混在了一起。

改的地方：
- `terminal.html` 的 `aucBiasCol(v)` 整体重写为五档（≥25 红 / ≥15 淡黄 / ≥5 灰 / ≥0 橙 / <0 金）
- `aucBiasTip(r)` 浮窗改成列五档实测胜率 + 新染色顺序；口径文字从 MA20 改成 **MA21**
  （旧文案误写 MA20，`engine.bias20` 是历史遗留的变量名，实际算的是 MA21）
- 表头 title 与「竞价选股」按钮 title 同步改文案

### ② 去掉「昨收阴线」淘汰

这是一个逻辑互斥的死结：「弱转强」形态的判据**必须**要求昨日收阴线
（`type_text()` 里 `prev_yin and prev_up_vol and prev_zt5 and prev_vr5 > W2S_VR_LO`），
而硬门槛里又有一条「昨收阴线 → 淘汰」。结果 17 天里出现的 **9 只弱转强全部被自己的门槛拦掉**，
等于弱转强永远进不了列表。

用户 m28590 拍板：**去掉这条淘汰规则**，「票能不能放进来本来就不限制昨天的 K 线是阴线还是阳线」。

改的地方：
- `auction_scan.py` 的 `classify()` 删掉 `if not r['prev_bullish']: miss.append('昨收阴线')`
- `auction2_scan.py` 的 `classify2()` 同步删掉（用户明确要求「一起改」），文件头口径说明与启动日志同步改
- `prev_bullish` / `prev_yin` 两个字段**照旧下发** —— 前端弱转强的彩虹染色要用 `prev_yin`

## 不影响历史

`RULE_VER` 没改（打板仍是 `v445`、选股仍是 `v449`），
`server.py` 里 `_rejudge_old_auction_rows()` 的守卫 `rule_v == RULE_VER` 命中后直接 return，
所以**17 天归档与现有缓存一行都不重判**，只影响今后的扫描。

## 验证

- `python -m py_compile` 两个 py：exit=0
- `_chk286.py`：`script blocks = 24 / failed = 0`
- 单测：`classify(prev_bullish=False)` → `verdict=exec / reason=全条件达标`；
  `classify(无20日涨停)` → `verdict=no / reason=20日内无涨停`；`classify2` 同理；
  `prev_bullish`/`prev_yin` 字段仍在
- 浏览器实测：`aucBiasCol` 13 档边界全通过；表格 30 行逐格比对渲染色，28 行直接命中，
  另 2 行（显示 `5.0%` / `0.0%`）是**显示精度**造成的测试假象（真实值 4.96% / −0.04%，代码分档正确）
- 服务重启后 `/api/status` 200，缓存 54 行 `rule_v` 全为 `v445`（未重判，符合预期）

---
# v2.455 — 2026-12-08

## 这次解决什么

v2.454 上的「券商启动」触发口径从 **口径 D** 换成 **混合A**。
原因：分母从 10 日改成 5 日后，**2026-06-22 被漏掉了** ——
那天 5 日量比只有 1.70（不过 1.8），但 10 日量比有 2.10（过 2.0），
而科创板在那天后 2 日涨 +2.08%、3 日涨 +6.02%。只用一个窗口必然要放弃其中一边，
所以改成**两个窗口任一达标即命中**。

## 触发条件（口径 混合A）

- 涨幅 **≥ 2.0%**
- 且（5 日同期量比 **≥ 1.8** **或** 10 日同期量比 **≥ 2.0**）

两个窗口的分母都是「到同一时点的累计成交量」，盘中与收盘同口径。

### 为什么不是别的组合

9 格（3 指数 × 持有 1/2/3 日，已排除 924 簇）对比：

| 口径 | 命中数 | 9格均胜 | 均值 | 06-22 |
|---|---|---|---|---|
| 严格D（2.0 / 2.0 / 前10日） | 30 | 60.00% | +0.586% | 命中 |
| D+5（2.0 / 1.8 / 前5日） | 39 | 58.40% | +0.612% | **漏** |
| **混合A（vr5≥1.8 或 vr10≥2.0）** | **41** | **58.81%** | **+0.632%** | **命中** |
| 混合C（vr5≥2.0 或 vr10≥2.0） | 36 | 61.42% | +0.629% | 命中 |

n=30~41 时 58.4~61.4 的胜率差**都在噪声范围内**，真正有意义的差别只有
「06-22 漏不漏」这一条 ⇒ 选样本最多、均值最高、且保住 06-22 的混合A。

2026 年内命中 5 次：04-08 / 04-10 / 06-12 / 06-15 / 06-22 / 08-26 / 11-02 / 11-27。

## 悬停浮窗的变化

命中时那两行改成各占一格、各自染色，一眼看出是哪条腿触发的：

```
信号  +6.40%   5日量比 1.70 ✗   10日量比 2.10 ✓
门槛  涨幅≥2.0% 且（5日≥1.8 或 10日≥2.0）
```

门槛值全部由后端 `/api/broker_signal` 的 `pct_min` / `vr_min` / `vr_min2` 下发，
**不写死在前端** —— 以后再调口径只改 `engine.py` 那五个常量，浮窗永远显示当前真实门槛。

## 几个实现上的讲究

- 两个窗口**必须同源**：5 分钟K 不够 10 天就**两个都降级**成 CSV 全天口径，
  绝不「5 日用同期、10 日用全天」混口径 —— 那样两个门槛就没法比了。
- `_broker_5min_days()` 的「今年不足 N+2 天才拉去年」判定从 5 改成 10（长窗口要前 10 日）。
- 前端 30 秒轮询的「变没变」判定加上 `vr10`，否则只靠 `vr5` 变才重绘会漏。

# v2.454 — 2026-12-08

## 这次解决什么

顶栏后两格的右键备选指数菜单里多了一个**「证券」**（同花顺一级行业 881157）。
选中它之后，终端会在盘中持续盯它的量价；一旦满足启动条件，
「证券」两个字就自动变成**「券商启动」并染成彩色**，不满足时照旧按普通指数的规则染色。

## 触发条件（口径 D，后面可能调）

- 涨幅 **≥ 2.0%**
- 且 同期量比 **≥ 2.0**（分母 = 前 10 个交易日、到同一时点的累计成交量）

这是唯一在「剔除 924」「剔除 2024 全年」两个稳健性测试里都没垮的口径，5 年 35 次命中。
2026 年内命中 4 次：04-10 / 06-15 / 06-22 / 11-27。

## 盘中怎么算的

- 今日累计量 / 涨幅 = 同花顺指数实时快照
- 前 10 日同期累计量 = 同花顺 5 分钟K（748KB/次，缓存 10 分钟，不会每轮重拉）
- 拉不到 5 分钟K 时降级成「前 10 日全天量均」—— 这个降级**只会低估不会高估**，
  宁可漏报不会误报

## 几个实现上的讲究

- 881157 的日K 在 kline_data/sector_index/ 下（8 列），与普通指数的 index_daily/（6 列）
  是两套通路。登记表给它单开 src='sector'，**绝不并进普通指数那一套**，
  否则会被当成 6 位数字的 sh/sz 代码去拼新浪/腾讯，静默写进垃圾数据。
- 前端每 30 秒单问一次信号（只在顶栏真的摆着「证券」时才问，没摆一个请求都不发）。
- 鼠标悬停浮窗在命中时会多一行信号明细（涨幅 / 量比 / 口径 D ✓），不命中时什么都不加。

---

# v2.453 — 2026-12-07

## 这次解决什么

「数据同步」是从 GitHub 拉别人推上去的数据 —— 但第三方用户如果几天没开终端，
本地就会缺好几天历史，「快照更新」一次只补最新一个交易日，缺多了补起来极慢甚至失败。
新增**「数据修复」**按钮（设置窗口 → 版本框，排在「数据同步」前面），
本地缺了自己去同花顺历史接口补齐。

## 修哪三块

| 块 | 数据 | 补法 |
|---|---|---|
| ① 个股日K | `kline_data/daily/*.csv` 5593 只 | 同花顺 `historical` 接口，**价格取 `adjust=forward`、成交量取 `adjust=none` ÷100** |
| ② 板块指数 | `kline_data/sector_index/*.csv` 710 个 | `sector_kline` 现成四件套 |
| ③ 行业/概念映射表 | `ths_industry.csv` / `ths_concept.csv` | `sector_kline` 现成同步 |

个股遇到除权记录（`exrights_log.json`）时，**整段历史价按除权因子重算**，
保证新补的行与旧行口径一致。

## 三条实测出来的口径（与最初设想不同）

1. **成交量必须取 `adjust=none`** —— `forward` 的 volume 会被 adjust 调整，
   实测 `SH603596` 的 `fwd/本地 = 170.52`（266 天里只 19 天吻合），
   而 `none/本地 = 100.00`（266/266 全吻合）。
2. **量取整用 round 不能用 floor** —— 本地两种口径混用（`SH600011` 全 floor、
   `SH600028` 多数 floor 但 4 天 round、`SH600157`/`SH600410` 有比 round 还大 1 手的）。
   实测 floor 版不匹配 **17,295 格 / 5190 只**，round 版只 **39 格 / 44 只**。
3. **市值三列只能推算，不能从接口取** —— 同花顺 `historical` 不给股本。
   股本 = 「最近一行有值的市值 ÷ 当日收盘」，再用「新收盘 × 股本」推新行。
   实测推算与真值误差 ≤ 0.0058%。

## 🔴 市值列的已知局限（重要）

本地市值列**只有最近若干行有值**，且因票而异：`SH601398`/`SH600519`/`SH688825` 只有 **6 行**
（2026-11-27 起），`SZ000001` 16 行，`BZ920000` 19 行。
**如果缺失天数 ≥ 该票市值有值的行数，就推不出股本 ⇒ 新行市值列留空**
（结果里如实上报 `cap_blank=True`，不会用旧市值冒充）。
这不影响价格与成交量，只是市值类指标（`AY_STRONG` 昨竞价额门槛、
流通市值 160~400 亿筛选）在补齐后需要重新跑一次扫描。

## 其他细节

- **只在非交易时段可用**（后端有闸，交易时段点按钮会直接拒绝并说明原因）
- 后台线程跑，按钮立刻返回，前端每 2 秒轮询 `/api/kline/repair/progress`
- 跑完自动清 6 个缓存（`ma`/`engine`/`regime`/`sector_kline`/`misc`/`board_rank`），
  **刷新页面即可，不用重启**
- **空文件也能救**：本地文件只剩表头（或一行都没有）时，往前拉满 400 天历史
- 退市/长期停牌股同花顺返回 `code=1002` 拉不到 → 记入 `fails` 不算失败
- `getaddrinfo` 在请求期间临时恢复双栈（同花顺域名在强制 IPv4 下会被掐断）

## 实测（真实数据，全市场）

删掉全市场个股日K最近 8 个交易日（5580 只票 / 44,607 行），跑修复：

```
用时 629.7 秒
个股 5593 只：补 5415 只 / 已最新 167 / 失败 11（退市）   新增 43,287 根
板块指数：新增 0 根 / 修正 0 根 / 仍落后 0 个
映射表：改动 0 行 / 新增 0 行
```

修复后与备份逐格比对：

```
完全一致 5479    日期集合不同 0    市值列不同 0
volume 不同 44（39 格 ±1 手 + 4 只北证）
价格不同 70（13 只除权股整段修正 + 57 只同花顺 fwd 固有算法差）
```

## 改动文件

- `quant_terminal/kline_repair.py`（新增，23,370 B）
- `quant_terminal/server.py`（新增 2 个路由：`POST /api/kline/repair`、`GET /api/kline/repair/progress`）
- `quant_terminal/terminal.html`（新增「数据修复」按钮 + `dsKlineRepair()`/`dsKlineRepairPoll()`）

# v2.452 — 2026-12-06

## 这次解决什么

「行业趋势全量窗口」(细分 / 上级) 和「概念趋势全量窗口」三个页面的列太挤、信息噪音大：

1. `all: 2/9 | 22%` 那一列的 `all:` 前缀是多余的 —— 列表里没有第二个 `all` 概念，白占宽度
2. 「名次升降 + 成分股增减」徽标列（`2↑ --` / `7↑ ↓1`）几乎没人看，而它对**指数本身**的强弱
   没有任何说明 —— 真正有用的是「这个板块指数现在是上升趋势还是下降趋势」

## 改法

**① 去掉 `all:` 前缀，并把这一列往前挪一位**

原顺序：涨跌幅 → 最大市值 → `top5 n/m` → `all: n/m | pct%` → 名次升降徽标 → 评级 → 涨停
现顺序：涨跌幅 → 最大市值 → `n/m | pct%` → `top5 n/m` → **指数趋势** → 评级 → 涨停

列宽 `TC_W.allrate` 108 → 88（去掉前缀后实测最长内容 `3/17|18%` 只要 56px，留足余量）。

**② 徽标列换成「指数趋势」描述词，与顶栏指数栏同一口径**

调用的是顶栏那个函数本身（`engine._regime_from_rows`，MA21 + ADX(14) + 20 日高低，8 档：
上升趋势 / 下降趋势 / 震荡 / 偏多震荡 / 偏空震荡 / 底部蓄力 / 低位盘整 / 弱势探底），
配色直接复用顶栏的 `IDX_REGIME_COLORS`（深色浅色各一套）。鼠标悬停可看 ADX、
收盘偏离 MA21 的百分比、DI 差值。

> 注意这与本窗口原有的「评级」列**不是一回事**，两者并列显示：
> 「评级」= 板块均线排列 + 成分股多头占比（规则 B）；「指数趋势」= 板块指数自身的
> ADX 趋势强度（规则 A，即顶栏口径）。空头侧两者完全一致，多头侧 B 滞后 A 约 5 个交易日。

**③ 拿不到指数趋势时显示 `--`（灰色）**，不显示 0 也不留空 —— 指数 K 线不足 30 根的板块
确实算不出 ADX，如实标灰。

## 实现要点

- 后端新增 `_idx_regime_map() / _idx_regime() / _idx_regime_attach()`（900 秒缓存），
  挂在 `/api/sector_ma`、`/api/concept_ma`、`/api/parent_sector_ma` 三个接口上，
  并在 **`/api/snapshot` 读档时补列**（上级窗口优先读存档，旧存档没有这一列；只改内存、
  不写回磁盘，只补不判过期）。补丁块用 `# >>> IDXREGIME BEGIN v2.452` 标记包起来，便于回退。
- 前端新增 `tcRegimeCell()`，`tcAllCell()` 去掉前缀并加 `white-space:nowrap`；
  `maDual()` / `_maBaseTip()` / `_maDeltas` 的定义与赋值**全部保留**（只是不再渲染），
  想把徽标列加回来只需在托盘里再插一行。

## 实测

三个窗口共 589 行（细分 257 / 上级 90 / 概念 242）全部带上指数趋势，**缺 0 行**；
行高全部一致 22.67px 无折行，无横向溢出；all 列宽 88px、最宽内容 55.86px，
趋势列宽 50px、最宽内容 40.49px，**裁切 0 处**；深色 7 档、浅色 7 档配色全部生效。

# v2.451 — 2026-12-05

## 这次解决什么

「刷停」(实时刷新开关) 盘中使用体验很差 —— 经常拉不到数据、还会让终端变卡。
排查下来**不是高并发**，是**单次请求的上限写得太保守**，把请求数放大了 2.5~16 倍。

## 根因

`terminal.html` 的 `qcyTick()` 每 30 秒只发 **1 个** HTTP 请求、单次一批 ≤ `QCY_CHUNK=800`、
有 `QCY.busy` 互斥、`document.hidden` 时跳过；后端 `_qc_fetch_fuyao / _qc_fetch_tencent / _qc_fetch_sina`
也全是 `for` 循环**串行**分批。**全程零并发。**

真正的问题是分批粒度：

| 数据源 | 改前 | 实测能承受 | 1200 只票的请求数 |
|---|---|---|---|
| 同花顺 | 200 | **500**（1000 报 HTTP 400） | 6 → **3** |
| 腾讯 | 50 | **800** | 24 → **2** |
| 新浪 | 50 | **800** | 24 → **2** |

`quote_cycle.log` 的 241 行统计也印证了这一点：失败 **fuyao 132** / 缺票 fuyao 74 /
失败 tencent 29 / 失败 sina 6，真实报错是 `同花顺限流 HTTP 429`、
`Remote end closed connection without response (9676ms)`、`_ssl.c:993: The handshake operation timed out`。
30 秒时间片里某家失败一次就被记进 `_QC_STATE['bad']` 拉黑，整片交给别家兜底 —— 请求越多，撞限流的概率越大。

顺带澄清一个**误报**：日志里的「缺票 40/41」不是丢数据，是停牌股。
全市场 5585 条快照里有 7 只 `close=0`（如 `002717 *ST岭南`），腾讯和新浪给的原始值就是 0，
`server.py` 的 `close>0` 过滤是对的。

## 改动

### 一、分批量改成实测值（`server.py`）

新增两个常量，回退就是改回 `200 / 50`：

```python
_QC_CHUNK_FUYAO = 500     # 同花顺: 实测 500 全成功, 1000 报 HTTP 400
_QC_CHUNK_TS    = 800     # 腾讯/新浪: 实测 800 只 0.15~0.18 秒
```

实测耗时（`_p451_perf.py`，1200 只票）：

| 数据源 | 改前 | 改后 |
|---|---|---|
| 同花顺 | 6 次请求 / 1.86 秒 | **3 次 / 1.01 秒** |
| 腾讯 | 24 次请求 / 4.22 秒 | **2 次 / 0.50 秒** |
| 新浪 | 24 次请求 / 2.86 秒 | **2 次 / 0.64 秒** |

### 二、「刷停」开关改成图标按钮（`terminal.html`）

原来是一个「○ 刷」文字按钮，现在改成 19×15 的方形图标按钮，**两种状态一眼可辨**：

- **正在拉取** → 两竖线 `II`（像视频暂停键），青色 `var(--cyan)`；连续失败时变橙色 `var(--orange)`
- **暂停 / 非交易时间** → 播放三角 `▶`，灰色 `var(--tx3)`

用内联 SVG 而不是字体符号，因为中文字体里 `❙` / `▶` 的字宽和基线各家不统一，换机器会跳。

悬停浮窗（走终端自建的 `data-bs-tip`，不是原生 `title`）会显示：
「每 30 秒刷一次、每次换一家源(同花顺→腾讯→新浪) / 下一轮 N 秒后 / 上一次用 xxx HH:MM:SS / 现在正在拉取 / 已失败 N 次」。

**踩到的坑**：第一版写的是 `el.title=...`，但本终端的 `bsConv()`（`terminal.html:3988`）
见到 `title` 会**永久摘走**并搬进 `data-bs-tip`，而它只在 DOM 变化时触发 ⇒ 动态 `title` 时灵时不灵。
改成直接写 `data-bs-tip` 并把按钮静态 HTML 里的 `title` 一并换掉。

**失败态边框**：第一版只把字色变橙、边框还是青的，看起来像「点了一半」；现在边框跟着字色一起变。

## 验证

- 分批量：`_p451_perf.py` 四档规模（41 / 200 / 800 / 1200 只）× 三源，全部有价、零异常
- 图标：Playwright 实测两种状态 —— 暂停 `rects=0 paths=1 color=rgb(90,90,99)`；拉取中 `rects=2 paths=0 color=rgb(0,200,224)`；
  浅色主题下 `--cyan #006d86` / `--tx3 #8b95a3` / `--orange #a85a08`，失败态字色边框同为 `rgb(168,90,8)`
- JS 检查：`script blocks = 24 / failed = 0`
- **打板零污染**：`auction_scan.py` sha16 仍 `32e416c4fd01dfc8`；`data_archive/scan/` 17 个文件大小与哈希逐个未变；
  `data_archive/scan_auction2/` 里 2 个文件，`scan/` 里的 auction2 污染文件数 = 0

---

# v2.450 — 2026-12-05

## 竞价选股: 独立存档目录 + 自动启动(链式, 距打板 >= 10 秒)

用户需求 (m23554): 「用新的文件夹(和竞价打板的存档文件夹不同名)放存档文件, 放在"竞价打板"的选股存档文件的上一级文件夹中, 方便我调取查询。自动跑选股的时间比打板晚 10 秒就行, 避免拉频繁了被限流。」

### 1) 独立存档目录 `data_archive/scan_auction2/`

- `archive.py` 新增 `SCAN2_DIR = os.path.join(ARC_DIR, 'scan_auction2')` —— 与打板的 `SCAN_DIR`(`data_archive/scan/`) **同级**(都在 `data_archive/` 下) 且不同名。
- `_scan_path / _same_day_scans / save_scan / _trim_scans / list_scans / load_scan / scan_days` 全部加 `scan_dir=None` 形参, 内部 `_sd = scan_dir or SCAN_DIR` —— **默认行为一字不变, 打板零风险**。
- `selftest()` 新增 `days_auction2`。
- 🔴 **为什么绝不能复用 `scan/`**: `archive.py:52 SCAN_KEEP_PER_DAY = 1` 每个决策日只留 1 份, `save_scan` 写完会 `os.unlink` 同日旧档 + `_trim_scans` 兜底 ⇒ 两个模式混进去会互相删除对方那天唯一的存档。而打板那份是 09:25 竞价快照, 过 09:30 永久不可再生。
- 文件命名与打板完全一致: `auction2_<决策日>_<存盘日-时分秒>_<池+档位>.json` + `auction2_latest.json`。
- `server.py`: 归档分支 `elif mode == 'auction2': _arc.save_scan(..., scan_dir=_arc.SCAN2_DIR)`(**打板那一支一个字节没动**); `/api/archive/scans` 与 `/api/archive/scan` 按 `mode == 'auction2'` 选目录 —— 后者必须按 mode 选, 否则读 `scan/` 会拿到打板那份张冠李戴。

### 2) 自动启动 = 链式跟随(不是固定时点)

🔴 **为什么不能做成独立的 09:25:40 时点**: `run_scan_async()`(`server.py:2116-2127`) 用**单例 `SCAN_STATE` + `scan_id` 换代**, 晚起的扫描会把先起的那个顶掉 —— 旧线程在 `_check_scan_id` 抛 `_ScanCancelled` 静默退出, 连结果、缓存槽、归档都不写。打板实测 3~20 秒, 若 09:25:40 直接起选股**极可能把打板掐掉**, 而打板的竞价数据过 09:30 永久丢失。

⇒ 方案 = 在 `_auto_scan_auction()` 末尾起一个 `auto-auction2-chain` 守护线程:
1. 1 秒粒度轮询等 `SCAN_STATE['running']` 变 False, 上限 `_AUC2_MAX_WAIT = 45.0` 秒; 超时则**放弃**并弹红色气泡(文案含「绝不顶掉打板」), 且**不记 `_AUC2_CHAIN['day']`** ⇒ 当天稍后还能补链。
2. 补足到距打板起跑 `>= _AUC2_MIN_GAP = 10.0` 秒(避开限流)。
3. `_AUC2_CHAIN['day']` 一天只链一次。
4. 起 `run_scan_async('auction2', _ln, 'auto')`, 档位沿用打板同一个 `_ln`(来自 `auto_task.ui_lines()` 心跳, 非法兜底 `'4'`)。

- `auto_task.py` 新增 `notify(title, line, level='info', task_key='')` = `_log_add` + `_ev_add(..., 'auc2', task_key)` 供链式线程发气泡。
- **不进 `SLOTS` / `status()` / `run_now()` / `_done`** —— 它不是一个独立时点, 没有自己的时刻表。

### 3) 前端文案修正

- 状态条 tips 与按钮 title 里「本模式不写入每日归档(打板数据一个字节不动)」**已过时**, 改为「存档: data_archive/scan_auction2/ (独立目录, 与打板 scan/ 同级, 互不覆盖)」。
- 调取方式 = 直接打开项目 `data_archive\scan_auction2\` 文件夹(终端内没有前端存档列表, 打板也没有 —— 两者保持一致)。

### 4) 验证

| 层 | 结果 |
|---|---|
| 单测(archive 分流/去重/一天一份/路径穿越/打板零变化) | 39/39 PASS |
| 链式线程(从源码原文抽出整块 exec, 假 time/threading/SCAN_STATE) | 26/26 PASS |
| 端到端(真实跑 `/api/scan/start?mode=auction2` -> 落盘 -> 读档 -> 跨目录读被拦) | 37/37 PASS |
| JS 检查 `_chk286.py` | script blocks 24 / failed 0 |

链式线程实测: 打板 3 秒 -> 选股 10.0 秒起; 打板 20 秒 -> 20.0 秒起(不多等); 打板 60 秒不结束 -> 不起选股, 45.0 秒放弃; 同日重复触发 -> 只起一次; 隔天 -> 正常起。

### 5) 打板零污染

`data_archive/scan/` 17 个文件哈希 + `auction_scan.py` sha16 (`32e416c4fd01dfc8`) 在全部改动前后**逐项一致**; 打板缓存槽内 `auction2_info` / `auction2_refs` 均为 None, 两模式完全隔离。

# v2.449 — 2026-12-05 「竞价选股」模式正式开放 + 「行业突破」改名「板块突破」

## 改了什么

新增**第 10 个扫描模式「竞价选股」**（`mode='auction2'`），与「竞价打板」完全并行、互不干扰。
「行业突破」按钮改名「板块突破」（v2.448 已把概念突破并进去，名字统一）。

### ① 新建 `quant_terminal/auction2_scan.py`（35,728 B）

**不复用打板的判定，只复用它的取数** —— `from auction_scan import _A` 借 85 个顶层符号
（行情快照 / K 线读取 / 涨停价 / 一字板参考 / 字段格式化），判定与常量全部自己一套：

| 项 | 竞价打板 | 竞价选股 |
|---|---|---|
| 流通市值 | < 160 亿 | **160 ~ 400 亿** |
| 现价上限 | ≤ 50 元 | **≤ 100 元** |
| 昨日成交额 | ≥ 5000 万 | **≥ 1 亿** |
| 昨日竞价额 | ≥ 3000 万（`AY_STRONG`） | **> 1000 万** |
| 20 日涨停 | 必须有 | 必须有（不变） |
| 昨日阳线 | 硬条件 | **照搬打板不动**（用户 m22569 明确） |
| 其余 12 条 classify / 5 道 hard_gate | — | 逐条同打板 |

- `classify2()` 十三条（打板 12 条 + 新增 ⑬「昨竞价额 >1000 万」）
- `hard_gate2()` 五道（昨竞价额那道取严格 `>`，==1000 万 拦掉）
- `judge_verdicts2()` 与打板逐字同构，只换 `AY_STRONG=1e7`，**涨停判据一字未改**
- `scan2()` 粗筛改 `160.0 <= cap_yday <= 400.0`；**新增「昨竞价额」段对全部候选提前取昨日 09:30 bar**
  （打板是 `screen()` 之后才填 `auct_amt_yday`）
- `to_scan_rows2()` 直接复用 `_A.to_scan_rows(res)`，只改 `mode` / `mode_detail` / `rule_v='v449'`
- 独立日志 `auction2_YYYYMMDD.log`；一字板参考走独立 `scan_refs()`，**绝不进 results**

### ② `quant_terminal/server.py`（585,667 → 593,334 B，9+3 处补丁）

全部包在 `# >>> AUCTION2 BEGIN (v2.449)` / `# <<< AUCTION2 END` 标记里，日后可按标记精确摘除：

1. `auction2_off.flag` 压舱 + `SCAN_MODES += ('auction2',)`（存在 flag 文件则不启用）
2. `_cache_scan_slot()` 加 `auction2_info` / `auction2_refs` 两个落盘键
3. `_rejudge_old_auction_rows()` 改 `mode not in ('auction','auction2')`，按 mode 选模块
4. 预加载 `engine=None`（本模式直打腾讯快照 + 本地 CSV，不需要 engine）
5. `on_progress` 阶段文本
6. **扫描分支** `elif mode == 'auction2':` → `scan2` → `to_scan_rows2` → `_m4_bulk`
   → `SCAN_STATE['auction2_info']`（含 5 个口径键 `cap_min/cap_max/price_max/yday_amt_min/auct_amt_yday_min`）
   → `SCAN_STATE['auction2_refs']`
7. `/api/scan/result` 加 `elif mode == 'auction2':`
8. `/api/scan/cache` 的 `slot` **白名单**加两键（该字典是白名单，不列出就不下发）
9. `_patch_scan_slot()` 的 `_buckets` 加 `slot.get('auction2_refs')`
   —— 修「参考票实时价刷不进缓存」（v2.395 那个 bug 的 auction2 对应面）
10. `_summarize_result()` 加 auction2 分支 —— **这个漏了会整个 `/api/scan/result` 返 HTTP 500 空 body**
11. `/api/scan/result` 第二段 if/elif 链末尾加 `elif mode == 'auction2': pass` —— 否则 `module_stats` 被覆盖

### ③ `quant_terminal/terminal.html`（1,686,798 → 1,689,822 B，41+2 处补丁）

- 新增 `function isAucMode(m){ return m==='auction'||m==='auction2'; }`，把原来 36 处写死的 `mode==='auction'`
  判定统一换成它（**不复制第二套渲染逻辑**）
- `isScanMode()` / `btnBright()` 的 `ids` / `viewCached()` 的 key+ps+labels / `startScan()` 的 ps+labels
  / `startScanPoll()` 的跑马灯 / `setStMode()` 的 `modes` 全部加 `'auction2'`
- `peakMark()` 给 auction2 新标记 `'2'`（否则表头不会重建）
- `resetTableHead()` / `pxDistRecalc()` / `pxDistCol()` / `pxDistBold()` / `renderTable()` / `sortResetIfModeChanged()`
  / `applyBoardFilter()` / `boardFilterSync()` / `mhFilterSync()` / `mcapLoad()` / 8 个长按切档守卫
  全部走 `isAucMode()`
- `renderAuctionBar()` 按 `info.cap_min != null` 判模式，标题显示「竞价选股」并在浮窗追加口径行
- 参考条文案按模式切换：打板「沪深主板+双创+北证」/ 选股「仅沪深主板(本模式候选池)」
- **新增 `aucCapBounds()` / `aucCapCol()`**：流通市值染色按模式给区间
  （打板「≥160 标红」/ 选股「<160 或 >400 标红」）。
  🔴 两个模式的**边界等号归属相反**（打板 `>= 160` 淘汰、选股 `<160 或 >400` 淘汰），
  第一版统一用 `>` 导致打板 160.0 不再标红，已修
- 删掉 `auc2Placeholder()` 占位函数，按钮改成 `viewCached('auction2')` / `startScan('auction2')`
- 「行业突破」→「板块突破」（`btn-bk-ind`，文字与 title）

## 为什么这么改

用户 m22500 定案：「昨成交额≥五千万不够了，改成≥1亿。昨竞价额只要＞1000万就放进去，
我自己会根据"昨竞额(万)"这个表头来二次筛选。现价50元上限提高到100元。
20日内涨停不可以被取消，没有涨停就没有资金关注度。出票量少是正常的，多了也选不过来。
昨阳线应该不是筛选的硬标准吧，因为弱转强需要昨日是阴线。」

用户 m22569 追加：「竞价打板不能动，竞价选股也照搬这个条件，只要能进选股列表就行，
你说了昨日不管阴线还是阳线都不影响它进选股列表，能不能进列表是其他四道关卡，这就是我想要的效果」

用户 m22333 硬约束：「做竞价选股全程不能导致竞价打板的代码和数据被篡改」。

## 实测（2026-12-05 15:12，mode=locked / date=2026-12-04 / auct_src=day0930 / 3.9 秒）

| 代码 | 简称 | 现价 | 涨幅% | 流通市值(亿) | 竞价涨幅% | 竞总比% | 昨竞额(万) | 昨额(亿) | 结论 |
|---|---|---|---|---|---|---|---|---|---|
| 600378 | 昊华科技 | 37.00 | 5.05 | 377.8 | 5.05 | 50.61 | 4653.6 | 3.11 | 可执行 |
| 600641 | 先导基电 | 36.00 | 5.14 | 318.6 | 5.14 | 3.60 | 5135.9 | 30.45 | 不合格 |
| 000158 | 常山北明 | 23.32 | 4.29 | 355.7 | 4.29 | 5.71 | 146156.8 | 64.11 | 观察 |
| 002065 | 东华软件 | 7.80 | 5.69 | 217.4 | 5.69 | 11.22 | 3583.7 | 6.11 | 可执行 |
| 002226 | 江南化工 | 7.46 | 10.03 | 179.6 | 10.03 | 26.21 | 2384.7 | 1.09 | 不合格 |
| 002716 | 湖南白银 | 7.42 | 1.37 | 170.0 | 1.37 | 2.72 | 1041.0 | 10.25 | 不合格 |

- `主推1 · 推荐1 · 备选1 · 观察2`，`n_exec=2 / n_watch=1`，一字板参考 11 只
- 口径硬校验违规 0 条；`mode` 全为 `auction2`、`rule_v` 全为 `v449`
- 浏览器（深/浅主题）：按钮「竞价选股」带 `lit`、状态条「竞价选股」、表头 13 列 `data-peak='2'`、
  8 个双档表头 opacity 成对无 `0/0`、`tableW=752.8 < wrapClient=762`（末列没被挤出）、
  代码列第 2 档流通值 6 只全 `var(--tx2)`（区间内合格不标红）、
  参考块收起 41px / 展开 203px 11 行
- 刷价回写：`POST /api/scan/cache/prices` → `patched:1`，参考票价改写成功，
  **`auct_pct` 未被污染**（v2.431 教训：判「当初那一刻」只能用不会被实时价覆盖的字段）

## 打板零污染（硬约束 m22333 的证据）

- `auction_scan.py` sha16 `32e416c4fd01dfc8` 开工前后**逐字节一致**
- `data_archive/scan/` **17 个归档文件哈希全部未变**、无缺失
- `save_scan()` 只认 `mode == 'auction'`，代码里无任何 `auction2` 字样
- 打板缓存同时读：`total=54 refs=13 auction2_info=None auction2_refs=None` —— 两个模式完全隔离
- 打板 54 只流通市值染色与改前规则（`mc>=160?red:(cap_near?gold:tx2)`）**差异数 = 0**
- 打板 `data-peak='a'`、13 列、`tableW=754.3 < 762`、只有 `btn-scan-auction` 带 `lit`

## 怎么关掉

在 `quant_terminal/` 下建一个空文件 `auction2_off.flag`，重启服务 ⇒ `SCAN_MODES` 不含 `auction2`，
前端按钮还在但扫描会回落到默认模式。删掉文件重启即恢复。

# v2.448 — 2026-12-05

## 改了什么
两个**纯前端**改动，模式代码一行未写。

### ① 「概念突破」合并进「行业突破」
- 删掉 `btn-bk-con` 那颗按钮，三颗按钮顺序变成 **「竞价打板」「竞价选股」「行业突破」**。
- 窗口标题从「行业突破 / 概念突破」固定为「**板块突破**」，标题右侧新增两颗切换 tab：**行业 / 概念**（照 v2.329 `.ma-tab` 范式，选中态红色高亮）。
- 新增 `bkSwitch(kind)` / `bkTabApply()`：切档只换 `bkSt.kind` + 重读落盘（`bkLoad()`），**不关窗、不重排几何**，`bkLoad` 自带的 `++bkSt.gen` 抢占照旧。
- `bkRunScan()` 的跑马灯 `_rbId` 与 `btnBright()` 的 `lit` 判断同步改成单颗 `btn-bk-ind`（窗开着就亮）。

### ② 「竞价选股」占位按钮
- 插在「竞价打板」与「行业突破」之间，`id="btn-scan-auction2"`，金色描边。
- **只是占位**：点击弹出 `#tv-tip` 说明浮窗（复用现成 `showTip` / `hideTvTip`，未新造 CSS），明说「模式代码一行未写」。
- ⚠️ 真开放前必须做：① `auction_scan.py` 里加一套独立参数（`MKT_CAP_MIN/MAX` 等），不能改打板常量 ② `server.py` 加独立 `mode` 分支 ③ **绝不能复用 `SCAN_STATE` / `save_scan`**（`archive.py` 一天只留一份 `SCAN_KEEP_PER_DAY=1`，混进去会永久覆盖打板那份不可再生的真竞价数据）。

## 为什么这么改
腾出按钮位给「竞价选股」；用户 m22333 明确要求「做竞价选股全程不能导致竞价打板的代码和数据被篡改」——本版只动 `terminal.html`，`auction_scan.py` / `server.py` / `data_archive/scan/` / `scan_cache.json` **一个字节未改**。

## 实测
- 三颗按钮顺序 `["竞价打板","竞价选股","行业突破"]`，`btn-bk-con` 已不存在。
- 开窗 → 标题「板块突破」，`行业` tab 高亮（`ma-tab on`），`bkSt.kind='industry'`，三列显示行业数据（延续 1 / 反转 6）。
- 点 `概念` → `kind='concept'`、窗口**不关**、`概念` tab 高亮、三列换成概念数据（主升 3 / 延续 0 / 反转 4），`#bk-msg` = `📂 落盘结果 · K线至 2026-12-04 · 12-04 20:14`。
- 切回 `行业` 数据恢复；关窗后 `btn-bk-ind` 的 `lit` 熄灭。
- 跑马灯 `rbSet('btn-bk-ind','bk',true)` → `btn go dim lit rb-flow`，关闭后恢复。
- 浅色主题 tab 选中色 `rgb(192,42,56)`、未选 `rgb(92,102,117)`。
- 回归：竞价打板 31 行、13 列表头全对、一字板参考块正常、详情页 169px 无溢出、`#dtl-sec` 下划线偏移 3px 正常。
- JS 检查 `script blocks = 24 / failed = 0`；`terminal.html` 纯 LF。

# v2.447 — 2026-12-05 个股详情页: 标题行四块与数据行对齐 + 新增「趋势」+ 基本面缩短 + 股东户数染色反转

## 改的是什么

用户 m22166 提了 5 项（附图 m22164）:

1. 红框里四个标题块(股票代码简称 / 涨跌幅 / 现价 / 所属行业)的边框和下面数据行的格子**没对齐**
2. 乖离MA21 后面**新增「趋势」**，用顶栏指数栏同一套判定逻辑和同一套配色
3. **基本面**这一行缩短: 总市值→总值、流通市值→流通值、流通股本→流通股，三个值四舍五入到整数
4. **股东户数**的「连续N期连续集中/分散」染色反转: 变集中=红、变分散=绿
5. (截图里发现的) 所属行业那条点状下划线正好穿过中文字形下沿，像字被划掉

## 改法

### ① 标题行改成 4 列 grid

原来 `.hdr` 是 `display:flex;justify-content:space-between`（四个块按内容宽度自然排开），
下面是 `.dl.g4{display:grid;grid-template-columns:repeat(4,1fr);column-gap:6px}` —— 两套排版，
边框永远对不齐。改成同一套:

```css
#stock-detail .hdr{display:grid;grid-template-columns:repeat(4,1fr);column-gap:6px;align-items:center;margin-bottom:3px}
#stock-detail .hdr>*{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
```

第二条是必需的: `1fr` 的格子不会因为内容长就变宽，长行业名(如「通信设备-通信网络设备及器件」)
会直接把字伸出格子外，必须截断成 `…`（数据行 `.dl .c` 早就有同样的规则，这里给标题行补齐）。

### ② 趋势 = 顶栏指数栏同一套实现

后端 `server.py` 的 `_dtl_extra()` 末尾局部导入 `engine._regime_from_rows` —— 就是顶栏
`/api/sentiment` 那个函数（MA21 + ADX14 + 20 日高低），**一字未改**，只是多喂一个个股 K 线:

```python
try:
    from quant_terminal.engine import _regime_from_rows as _rfr
    _d = _rfr(kl)
    if _d and _d.get('regime'):
        o['regime'] = _d['regime']
except Exception as _e2:
    _swlog('dtl_regime', _e2)
```

前端配色直接查顶栏那张表 `IDX_REGIME_COLORS`（`terminal.html:3068`，全局作用域，9 档），
所以两处永远一致，不会各写一套:

```js
var _rgCol=(!skel&&_rgTxt&&typeof IDX_REGIME_COLORS!=='undefined'&&IDX_REGIME_COLORS[_rgTxt])
          ?IDX_REGIME_COLORS[_rgTxt]:'var(--tx3)';
```

九档判定（`_regime_from_rows`，`engine.py:4959`）：ADX>25 且 PDI>MDI 且 收>MA21 → 上升趋势；
ADX>25 且 MDI>PDI 且 收<MA21 → 下降趋势；ADX>25 其余 → 震荡；ADX>20 且 收>MA21 → 偏多震荡；
ADX>20 且 收<MA21 → 偏空震荡；否则 收>MA21 → 底部蓄力 / 收>=20日低*1.05 → 低位盘整 / else 弱势探底。

### ③ 基本面缩短

```js
var fmc=function(v){return Math.round(v)};                      /* 原来只有 >=1000 才取整 */
var fs=(f.float_shares!=null)?(Math.round(f.float_shares)+'亿股'):'--';
mc='<b>总值</b>'  /  mc+=' <b>流通值</b>'  /  mc+=' <b>流通股</b>'
```

骨架态的 `--` 标签同步改（`#fund-msg` 初始文案）。

### ④ 股东户数染色反转

`loadHolderNum()` 里 `var tc=(tr.dir=='down')?'var(--green)':'var(--red)';` → 红/绿对调。
原来「户数减少=筹码集中=绿」和旁边「筹码:非常集中」的红是反的，看着别扭。

### ⑤ 所属行业下划线压到字底之下

`dtlSecRelink()` 给 `#dtl-sec` 写了 `text-decoration:underline dotted` 提示可点，但默认
`text-underline-offset:auto` 会让这条点线**正好穿过中文字形的下沿**（实测 glyph 盒
y=779.5 h=14，下划线画在 y≈790）。加一条:

```css
#stock-detail #dtl-sec{text-underline-offset:3px}
```

## 验证

- JS 检查 `script blocks = 24 / failed = 0`；`server.py` `py_compile` 通过
- **四块对齐**: 标题 4 块 vs 数据行前 4 格 x/宽差值**全为 0**（`dxDiff=0 dwDiff=0` ×4），
  四块宽均 175.5px，x = 977.3 / 1158.8 / 1340.3 / 1521.8
- **趋势**: `000536 华映科技 → 上升趋势 rgb(240,64,80)`；`002036 联创电子 → 底部蓄力 rgb(255,159,46)`；
  `600198 大唐电信 → 上升趋势 rgb(240,64,80)`
- `/api/detail_extra?code=000536` → `{"amt_now_yi":18.59,"turn_now":17.86,"vol_ratio_q":5.72,
  "amt_yday_yi":18.62,"turn_yday":29.93,"bias5":17.18,"bias10":27.16,"bias21":27.91,
  "zt20":3,"regime":"上升趋势","sec_pct":-4.8,"idx_bias5":-2.96,"ok":true,"code":"000536","sector":"面板"}`
- **基本面**: `总值110亿 流通值110亿 流通股28亿股 | 2026-09-30 EPS -0.247 营收-10.6%⚠️ 净利+5.3% ROE -97.1% 💣`
- **股东户数**: `连续3期连续集中` → `rgb(240,64,80)` 红
- 详情区 `scrollH 169 = clientH 169`，纵横均无溢出
- 深/浅两版截图均确认下划线不再穿字

## 教训

`terminal.html` 里 `var keys=['amt_yday_yi',...]` 是**跨两行**写的，第一版补丁按单行锚点匹配
报 `AssertionError: [fill_keys] inline hit 0`。好在 assert 在写盘之前，terminal.html / server.py
一个字节都没动（复核 `1,682,444 B / ec28d6c523f9f1f7`、`585,275 B / e99ac97dc92d31cf` 与开工时一致）。
**改多行数组/链式拼接前先 repr dump 确认形态**，别按印象写锚点。

# v2.446 — 2026-12-05

## 改的是什么

用户要求两件事：
1. 个股详情页每个信息块加边框 + 鼠标悬停选中效果，**没有点击交互**（纯视觉）
2. 「基本面」里的「业绩雷风险」文字改成炸弹图标；这一行过长时不再换行

## 改法

### ① 边框用 box-shadow 而不是 border

详情区高度是钉死的（`#stock-detail{height:...}`）。`border` 会占布局高度，17 个块上下各 1px
合计 20+px，一加就顶出滚动条。`box-shadow` 不进布局，**高度一个像素不变**。

```css
#stock-detail .dl .c,
#stock-detail .hdr>*,
#stock-detail .mod,
#stock-detail [data-hnum]{border-radius:3px;box-shadow:0 0 0 1px var(--bd2);
  transition:box-shadow .15s,background .15s}
#stock-detail .dl .c:hover,
#stock-detail .hdr>*:hover,
#stock-detail .mod:hover,
#stock-detail [data-hnum]:hover{box-shadow:0 0 0 1px var(--cyan);background:var(--bg3)}
```

**cursor 保持默认**（不给 pointer），因为明确要求「没有点击的实际交互功能」。

### ② 股东户数从基本面里拆出来

原来「股东户数」是 `loadHolderNum()` 用 `el.insertAdjacentHTML('beforeend', s)` 塞进
`#fund-msg` **内部**的，所以它和「基本面」共用一个 `.mod` 边框 —— 两行挤在一个框里，
不符合「每个信息块一个边框」。改成挂在 `.modules` 容器下、与 `.mod` 平级：

```js
var box=(el.closest('.modules')||el.parentNode);
var _old=box.querySelectorAll('[data-hnum]');
...
box.insertAdjacentHTML('beforeend', s);
```

同时给 `[data-hnum]` 补上与 `.mod` 一致的内边距/底色/左边框（否则两块视觉规格不一致），
并把 `updateHolder()` 的按钮选择器从 `#fund-msg button[data-hup]` 改成
`#stock-detail button[data-hup]`（按钮已经不在 `#fund-msg` 里了）。

### ③ 高度 164 → 170

拆块后多出一个 `.modules gap`(3px) + 一份 `.mod` 内边距(6px)，减掉原来那圈
margin/padding/border(8px)，净 +1px；再加上 💣 用 14px 撑高了基本面那行约 5px
⇒ 实测 `scrollH 167 > clientH 163` 顶出滚动条。加 6px 后 `clientH=169`，
最长的一只票也因为 `.mod` 已经 `nowrap+ellipsis` 不会再变高。

### ④ 炸弹

`业绩雷风险` 五个字换成 💣（14px，鼠标悬停有浮窗说明原因）：

```js
(risk?' <span title="业绩雷风险: 净利或营收同比为负"
   style="cursor:help;font-size:14px;margin-left:3px;vertical-align:-1px">💣</span>':'')
```

### ⑤ 长文本不换行

`.mod{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}` —— 超出部分截断成 `…`，
不换行。取舍：宁可在极长的一只票上少显示几个字，也不要让整块高度跳变。

## 验证

- 17 个块（标题 4 + 数据 11 + 基本面 1 + 股东户数 1）全部有边框
- 悬停实测：全部 `box-shadow: rgb(0,200,224) 0 0 0 1px` + `background: rgb(38,38,44)`；移开恢复
- `boxH=170 / scrollH=169 / clientH=169`，纵横都无溢出
- 3 只票（000536 / 600198 / 002036）逐只复测，`noShadow=0`
- 浅色主题：边框 `rgb(195,204,217)`，悬停同样生效
- 炸弹实测 `19.3×16 px`、`font-size:14px`、可见文本里已无「业绩雷风险」五个字

## 教训

- **锚点里带反斜杠的引号要分清两种形态**：JS 单引号串内的双引号是**字面不带反斜杠**的
  `style="cursor:help"`；而单引号本身要转义成字面 `\'`（char code 0x5c 0x27）。
  第一版按 `style=\"cursor:help\"` 找，命中 0 次。
- **GBK 控制台打不出 emoji**：`print('OLD: %r' % old)` 报
  `UnicodeEncodeError: 'gbk' codec can't encode character '\U0001f4a3'`。
  **补丁本身已经写盘成功了**，只是打印语句崩了 —— 遇到这类报错先确认文件有没有变，
  别急着重跑。含 emoji 的行一律写 UTF-8 文件再读。

# v2.445 — 2026-12-05

## 改的是什么

用户 m21902：`弱转强` 新增一档金色 —— 除 VR5 门槛外，其余三个前置条件不变，
把 `1.2 < VR5 < 1.5` 这段也标成「弱转强」，但**只染金色、不染彩虹**；
原来的 `VR5 >= 1.5` 仍是彩虹版（简称也染彩虹）。

起因是 12-04 的 `002086 东方海洋`：昨日(12-03)放量大阴线（量超前日 1.61 倍、开 5.07 收 4.46 −4.70%）、
5 日内有涨停(12-02 +10.12%)、今日竞价 +2.02% 红开，四条件里只差 VR5 = **1.38 < 1.5**，
于是被判成「首板 / 观察」，而它当天 **+7.91% 封板、全场第二**。

## 7 年 83.8 万行实测（决定这次不是拍脑袋）

口径：1500 只 CSV 随机采样(seed=7)、今日竞价红开、今开买 → 今收卖、剔 |ret| > 21%。
三个前置条件全满足后按 VR5 分档：

| VR5 区间 | n | 胜率 | 均值 |
|---|---|---|---|
| 0 ~ 1 | 1350 | 47.6% | +0.166% |
| 1 ~ 1.2 | 615 | 46.5% | +0.077% |
| **1.2 ~ 1.5** | **705** | **48.5%** | **+0.215%** |
| 1.5 ~ 2 | 844 | 46.6% | −0.009% |
| 2 ~ 3 | 958 | 44.2% | +0.032% |
| 3 ~ 5 | 632 | 46.5% | +0.256% |
| 5 以上 | 146 | 46.6% | +0.183% |

- `>= 1.2`（旧门槛）n=3285 胜率 46.3% 均 +0.111%
- `>= 1.5`（现行门槛）n=2580 胜率 45.7% 均 +0.082%
- 完全不加 VR 门槛 n=5250 胜率 46.6% 均 +0.121%

**1.2~1.5 段反而比 >= 1.5 更好**（+0.215% vs −0.009%），但 1.2~1.5 vs >=1.5 的均值差
+0.133pp、z = 0.61，**统计上不显著**。所以没有直接把门槛降回去，而是分两档染色：
彩虹（>= 1.5，已验证的强信号）+ 金色（1.2 ~ 1.5，观察级），用实盘继续收集样本。

## 改法

**后端 `quant_terminal/auction_scan.py`**

1. 新增常量 `W2S_VR_LO = 1.2`（金色版下沿，开区间：必须 > 1.2），`W2S_VR_MIN = 1.5` 保留给彩虹版
2. `type_text()` 的判据从 `_v >= W2S_VR_MIN` 改成 `_v > W2S_VR_LO`
   —— **两档都返回同样的文本 `'弱转强'`**，前后端区分靠 `prev_vr5`，不需要新增字段
3. `RULE_VER = 'v439'` → `'v445'`（让 `_rejudge_old_auction_rows()` 把旧缓存按新规则重算一遍）

**前端 `quant_terminal/terminal.html`**

4. 类型列染色拆两档：

```js
var _w2v=(r.prev_vr5==null?null:Number(r.prev_vr5));
var _ttW2=(_tt==='弱转强');
var _ttRb=_ttW2&&(_w2v!=null&&_w2v>=AUC_W2S_VR);   // 只有 >=1.5 才加 rb-txt on
var _ttCol=_ttW2?'var(--gold)'                      // 两档都是金底，彩虹档由 class 覆盖
```

5. 类型表头 title 补一句 `弱转强(彩虹=5日量比>=1.5, 金色=1.2~1.5)`

## 验证

- `type_text()` 12 项边界单测全过：`1.10→首板`、`1.21/1.38/1.49→弱转强`、`1.50/2.60→弱转强`、
  `1.38 但非阴线/量未超昨/5日无涨停→首板`、`1.38 + 昨日首板→一进二`、`1.38 + 昨二连板→二进三`、`None→首板`
- `rule_v` 升版后现网缓存自动重判：12-04 的 50 行里 `type_tx` 分布
  `{首板:23, 一进二:21, 二进三:4, 三进四:1, 弱转强:1}` —— 新增的那 1 只正是 **002086 东方海洋（VR5=1.38）**
- 浏览器实测（关过渡后读终态）：002086 类型格 `class=""`、`color:rgb(240,192,64)`（金）、无 `backgroundImage`；
  合成把 `prev_vr5` 临时改成 1.8 重画 → `class="rb-txt on"`、`backgroundImage` 为 `linear-gradient(90deg, rgb(255,59,59), …)`、
  `webkitTextFillColor` 变 `rgba(0,0,0,0)`（彩虹裁字生效）；还原 1.38 后回到金色
- 简称**不染彩虹**：`aucRainbowWhy()` 里仍写死 `AUC_W2S_VR = 1.5`，1.38 这档简称保持原色
- 浅色主题：金色为 `rgb(154,107,0)`（`--gold` 浅色值）、彩虹档仍是渐变裁字
- JS 检查 `script blocks = 24 / failed = 0`；`py_compile` 通过

## 教训

**「加了新字段之后守卫条件必须指向那个新字段」的第三次变体**：这次连字段都不用加，
只需把 `RULE_VER` 版本号动一下，旧缓存就会重判 —— 版本号比「字段非空」更能表达"规则变了"。
另外，`type_text()` 与前端 `aucW2S()` 的判据必须**永远同源**，
这次给 `type_text()` 放宽到 1.2 而前端 `aucRainbowWhy()` 保持 1.5，
是有意让两处**不一致**（一处判"算不算"，一处判"染不染彩虹"），已在两处代码里互相加了注释指针。

---

# v2.444 — 2026-12-05 「行业(细)/行业(上)」表头: 排序改右键单击, 左键长按只切档

## 改的是什么

用户报:「行业(上)和行业(细)两个表头点击切换的同时会触发按行业名称排序的操作, 把两个表头的排序交互改成鼠标右键单击, 点击切换表头的时候不能同时触发排序。」

v2.441 引入这组双档表头时, 照的是「代码/流通值」那一套: **左键单击 = 按当前档排序, 左键长按 1 秒 = 切档**。四组双档(竞价涨幅/代码/昨竞额/行业)全用这同一套手势。

问题出在行业这组特别容易误触: 想切档就按下鼠标, 但手指稍一松快(不足 1 秒)就变成"单击", 于是先排了一次序; 而长按到点切档后松手, `_lpSecFired` 标志虽然能吞掉紧随的那次 click, 但**按下到松开之间用户已经看到表格跳了一下** —— 体感就是"切档顺带把表也排了"。

## 改法

行业这一组**单独换手势**, 其余三组一个字不动:

| 操作 | 改前 | 改后 |
|---|---|---|
| 左键单击 | 按当前档排序 | **不做任何事** |
| 左键长按 1 秒 | 切「(细) ⇄ (上)」 | 切「(细) ⇄ (上)」(不变) |
| 右键单击 | 弹浏览器右键菜单 | **按当前档排序** |

- `_lpSecClick()` 去掉 `sortTable(...)` 调用, 只 `preventDefault + stopPropagation` 把这次左键单击吞掉
- 新增 `_lpSecCtx(ev)`: `preventDefault` 吃掉系统右键菜单 → 清掉可能还在跑的 `_lpSecT` → 按当前档 `sortTable(AUC_SEC_SIDE==='par'?'sector_par':'sector')`
- 表头 `th` 加 `oncontextmenu="return _lpSecCtx(event)"`, title 改成「**右键单击** = 按当前档排序; **左键长按 1 秒** = 切换「行业(细) ⇆ 行业(上)」；左键单击不排序(避免与切档冲突)」
- `window._lpSecCtx` 一并挂出, 与既有 `_lpSecDown/_lpSecUp/_lpSecClick` 同一批

## 验证

Playwright 真实鼠标事件(`page.mouse.down/up`, 不是 `dispatchEvent`), 每一步都取整表 30 行的代码序列做前后比对:

| 操作 | 期望 | 实测 |
|---|---|---|
| 左键单击 120ms | 档位不变、顺序不变 | `side=sub`、30 行代码序列逐位相同 ✔ |
| 左键长按 1150ms | 切到 `par`、顺序不变 | `side=par`、`body+=hdr-sec`、数据格变「半导体/建筑材料/…」、30 行代码序列逐位相同 ✔ |
| 右键单击(par 档) | 按上级行业排序、档位不变 | 首 6 行全「IT服务」、随后「自动化设备/专用设备」、`side` 仍为 `par` ✔ |
| 再右键一次 | 方向翻转 | 首 6 变「其他社会服务/农化制品/农产品加工/贸易/军工装备」 ✔ |
| 左键长按(切回 sub) | 回到 (细), 且排序结果保留 | `side=sub`、首行仍为排序后的「数字芯片设计」组 ✔ |

回归(其余长按列逐个真实点击):
- 「代码/流通值」左键长按 → `AUC_CD_SIDE` 由 `code` 变 `cap`, `body` 出现 `hdr-cd` ✔
- 「竞价涨幅/实体涨幅」左键长按 → `AUC_ET_SIDE` 由 `ap` 变 `et` ✔
- 「概念」表头左键单击 → `AUC_CON_FILTER=true`、表头显示「概念 · 筛」✔ (概念列本来就是单击, 不受本次影响)

## 教训

**同一套手势套到不同列上, 误触的代价不一样。** 竞价涨幅/代码/昨竞额这几列用户平时也常单击排序, 长按切档的"先排一次序"很难察觉(那两个档位的数据量级接近, 排序结果看着像没变); 行业这一组两档是"半导体 vs 数字芯片设计"这种完全不同的字段, 一排序肉眼立刻能看出来。所以**手势冲突不是全局统一就好, 要按列的实际使用频次判断谁该让位**。这里让排序退到右键 —— 排序是低频、可预期的动作, 右键不会误触。

---

# v2.443 — 2026-12-05 竞价打板表格列宽重排: 修「行业↔梯队」重叠, 收紧三组双档列间距

## 改的是什么

用户报:「行业表头和梯队表头的信息重叠了, 你在前面的改动造成了『实体涨幅』和『流通值』、『昨竞额(万)』和『竞总比』、『量比』和『昨总额(亿)』这几个表头之间的距离太宽, 压缩了行业和梯队表头之间的距离。」

拆开是两件事:

1. **行业列的内容压到了梯队列上** —— 这是真的重叠, 不只是看着挤。实测「数字芯片设计」(6 个汉字) 字形宽 66.7px, 而行业列只给了 46px 的 `min-width`, 右端越出单元格 15.7px, 直接盖在梯队列上。当天 5 行命中。
2. **三组双档列对称留白叠出了过大的视觉间隙** —— 每个双档格是 `<span class="hdr-swap">` 里两条绝对定位的 `<i>`, 内外各有一层 padding, 两列相邻时就是 4 层留白连在一起。

## 改法

### ① 行业列单独给 66px, 梯队收到 36px

`#result-table td.sec-cell>.hdr-swap` 与 `th[data-col="sector"]>.hdr-swap` 的 `min-width` 提到 **66px** —— 这是修重叠的关键一条: 行业数据格里的 `<span class="hdr-swap">` 是 `position:absolute` + `overflow:visible`, **即使第二档 `opacity:0` 隐藏着, 字形盒子照样占着位置**, 所以只改表头宽度没有用, 数据格也必须给够。

梯队列 32 → 36px(中文表头「梯队」19px, 32px 时两侧只剩 6px)。

### ② 竞价打板 13 列宽度整表重排

`resetTableHead()` 每次重建表头后会按 data-col 覆盖一遍宽度, **只对 `headMode === 'auction'` 生效**:

```
auct_pct 55  code 49  name 54  change_pct 43  auct_amt_yday 62  auct_ratio 49
vol_ratio 36  seal_rate 62  sector 88  zt_cnt 36  concept 132  turnover 43  verdict_tx 43
```

省宽的去处: 量比 50→36(-14)、梯队 44→36、竞总比 56→49、换手 50→43、竞价涨幅 64→55。
加宽的去处: **行业 56→88(+32)**、概念 112→132、昨竞额 46→62。

七种其它模式(峰100/峰55/峰20/glue/rebound/wave/pullback) 逐一切换实测, 列宽与改动前完全一致, 零污染。

## 验证

1707×979 视口 / dpr 1.5 / `#tbl-wrap` clientWidth = 762:

- `tableW = 752.8 ≤ 762`, 无横向滚动
- 13 列表头字形两两间隙: `16.6 / 14.3 / 34.2 / 22.8 / 18.2 / 10.0 / 26.9 / 38.7 / 27.9 / 15.8 / 118.1 / 22.7` —— **无一处 < 6px**
- 表头重叠 0 处, 数据格越界 0 处(遍历全部 30 行 × 13 列, 含隐藏档)
- 9 种 body 类组合(默认 / 四组各切第二档 / 同时切)逐一扫描, `hdrBad = 0`, `tdBad = 0`
- 深色/浅色主题截图各一张, 行业与梯队两列明显分开「数字芯片设计 | 1」

## 教训

**表头「挤」和表头「重叠」是两回事, 要分开量。** 元素盒子量不出重叠 —— `.hdr-swap > i` 是 `position:absolute`, 元素盒恒等于父宽。必须用 `document.createRange()` 量**字形盒**, 而且要把 `opacity:0` 的隐藏档也一起量(它的 `overflow` 是 `visible`, 视觉上不可见但几何上照样压在邻列身上)。起初只量可见档, 报告「零重叠」, 和用户看到的完全相反。

**验证 `opacity` 类改动必须先注入 `*{transition:none !important;animation:none !important}`**, 否则 `getComputedStyle` 读到的是过渡起点值。这是本项目第四次踩同一个坑。

---

# v2.442 — 2026-12-04

## 改的是什么

三件事，都是「让列表更好读」：

1. **「概念」表头：单击 = 筛选**（不再是排序）。用户原话：「概念没有排序的必要，一只股票有多种概念，本来就乱糟糟的」。
2. **六个数值列一律保留 1 位小数**：竞昨比 / 竞总比 / 量比 / 昨总额(亿) / 换手 / 乖离率。思路承接 v2.441 的「流通值只给整数」——**减少占位、增强可读**。
3. 概念筛掉了的行显示灰色 `--`，让人分得清「筛掉了」和「本来没数据」。

## 改法

### 1. 概念筛选（档位＝「温和」）

判据直接复用 `conceptSegs(r)` 已经算好的字段，一行 filter：

```js
var AUC_CON_FILTER=false;
...
if(AUC_CON_FILTER){
  segs=segs.filter(function(x){ return !!(x.hit || x.tier<=2); });
}
```

- `x.hit` = 该概念里有**别的票**一字板（就是会紫色呼吸的那个条件，`aurHitConcept(nm, r.code)`）
- `x.tier<=2` = 概念趋势「强多头(0) / 偏多(1) / 中性(2)」；`tier=3` 偏空、`tier=4` 无数据都隐藏
- 表头 `onclick` 从 `sortTable('concept')` 改成 `return aucConClick(event)`，切档后表头文字变 **`概念 · 筛`** 并染 `var(--orange)`
- **悬停浮窗始终给全量**（`conceptTipCell` 走 `data-con` 原串，没动）—— 有对照才有意义

### 2. 六列 1 位小数

主表与参考表一共 9 处 `fmt(x,2)` → `fmt(x,1)`；竞昨比的 `'x'+ahFmt(ayy,2)` 改成 `'x'+fmt(ayy,1)`（`ahFmt` 是缩单位用的，不是 `toFixed`，这里要的是小数位）。

## 验证

- `script blocks = 24 / failed = 0`
- 筛选：点一次 → 表头 `概念 · 筛`、`th.style.color=var(--orange)`、`AUC_CON_FILTER=true`；再点一次完全恢复。`603038` 从 `华为鲲鹏|鸿蒙概念|净水` 变 `华为鲲鹏|鸿蒙概念`（span 5→3），`603867`/`002069`/`001360`/`000545`/`001337` 这 5 只筛空后显示灰色 `--`；`data-con` 与浮窗名字数不变（14 个仍 14 个）
- 1 位小数实测：`13.3% x6.2 / 75.3 / 70.0% 4.9 / 11.2% 17.7%`；`002104` → `15.8% x98.0 / 44.6 / 60.5% 4.8 / 9.0% 9.4%`
- 13 列宽未变：`auct_pct 64 / code 54 / name 56 / change_pct 47 / auct_amt_yday 56 / auct_ratio 56 / vol_ratio 47 / seal_rate 62 / sector 56 / zt_cnt 41 / concept 112 / turnover 50 / verdict_tx 44`，`tableW=744 < clientW=752`、`overCount=0`、`lastRight=948 ≤ wrapRight=962`
- 深/浅主题截图均确认：表头 `概念 · 筛` 橙色、概念列表变短、空行灰 `--`

## 教训

**「⼀个 var 到底在哪一层」要验证**：`AUC_CON_FILTER` 写成 `var` 是模块级 IIFE 内的局部变量，`window.AUC_CON_FILTER = true` 这种外部赋值会**静默创建一个新属性**、`conceptShownHtml` 里读到的仍是旧值 —— 改完必须先 `renderTable()` 由真实点击驱动，再断言，不能靠外部赋值（v2.429 踩过一次同类，这是第二次）。

**`tvTxt` 在文件里有两处**（参考表 + 主表），光靠 `count==1` 断言会失败；正确的锚点要带上下文（主表那处紧跟 `var tvCol=aucTvCol(tv);`）。

# v2.441 — 2026-12-04 流通值取整 + 实体涨幅排序修正 + 「行业(细)/行业(上)」长按切档

## 改的是什么

用户 m20970 三条（第四条「概念列单击过滤」按他要求**只给结论、不动手**）：

1. 「流通值」列**去掉单位「亿」、四舍五入成整数** —— 只看盘子大小，不需要精确到小数。
2. 「实体涨幅」档的**单击排序串到了竞价涨幅** —— 长按切到「实体涨幅」后点表头，实际按 `auct_pct` 排。
3. 「行业」表头改名 **「行业(细)」**，并**长按 1 秒**切出 **「行业(上)」**（该股所属的上级行业）。

## 改法

### ① 流通值取整

- **`fmtCap` 一个字没改**（另有 8 处在用：详情浮窗总市值/流通市值、一字板弹窗、热榜两列、趋势模式行内流通市值、`aucCodeTip2` 浮窗），
  新增专用 `aucCapTxt(v)`：`null/NaN → '--'`，其余一律 `String(Math.round(Number(v)))`，**不带任何单位**。
- 表头悬停说明改成「流通值的单位是亿元，已四舍五入到整数、不显示单位（只看盘子大小）」；
  `aucCodeTip2` 浮窗里仍给精确值（`157.11亿`），并注明「列表里显示为取整后的纯数字」。
- **排序不受影响**：排序键始终是 `mcap_f` 的原始数值，`null` 恒沉底（`renderTable` 里的 `mcap_f` 分支）。

### ② 实体涨幅排序

- `aucEtClick(ev)` 原来无论哪一档都写死 `sortTable('auct_pct')` ⇒ 改成
  `sortTable(AUC_ET_SIDE==='et' ? 'body_pct' : 'auct_pct')`。
- **关键配套**：`body_pct` 必须在**排序之前**就挂在行对象上。原来只在渲染循环里算 `_eVal`，
  排序时 `a['body_pct']` 全是 `undefined` ⇒ 比较器恒返回 0、顺序一丝不动。
  现在在 `renderTable()` 的 `// 排序` 之前统一补：
  ```js
  if(mode==='auction'){
    rows.forEach(function(r){
      r.sector_par=(IND_PARENT[r.sector||'']||'');
      if(r.body_pct==null){
        var _o=_aucOpenOf(r), _px=(r.price!=null?r.price:null);
        r.body_pct=(_o&&_px!=null)?((_px-_o)/_o*100):null;
      }
    });
  }
  ```

### ③ 行业(细) / 行业(上)

- 新增 CSS 组 `body.hdr-sec` 8 条（与 `hdr-am`/`hdr-cd` 同范式），选择器**同时命中 `th[data-col="sector"]` 与 `td.sec-cell`**
  —— 行业数据格没有 `data-col`，只能靠类名限定。
- `aurSecTd(r)` 重写为双档 `<span class="hdr-swap"><i>…细分…</i><i>…上级…</i></span>`：
  - 细分档保留趋势色 `secColor(r)` 与一字板紫色呼吸 `.aur-hb`，**呼吸只挂第 1 个 `<i>`**（`aurHBPaint()` 改的是 `e.style.color`，
    所以呼吸标记必须落到 `<i>` 上而不是整个 `<td>`，否则上级那一档会一起变紫）。
  - 上级档取 `IND_PARENT[细分]`，用 `_pmaRowOf(par, curLines())` 的 `status/bullish_pct` 走 `ratingColor` 上色；查不到就灰 `--`。
- 长按状态机照 v2.440 范式：`AUC_SEC_LS='qt_auc_sec_side'` / `AUC_SEC_SIDE='sub'|'par'` / `_lpSecDown(1000ms)` / `_lpSecUp` / `_lpSecClick`。
  单击按当前档排序（`sector` / `sector_par`）；切到「行业(上)」时会先 `ensurePmaRows(curLines())` 再重画。
- 一字板参考表**固定显示「行业(细)」**，不给长按（参考表是纯展示，不需要切档）。

## 验证

- `script blocks = 24 / failed = 0`（`_chk286.py`）
- 13 列宽实测 `auct_pct 64 / code 54 / name 56 / change_pct 48 / auct_amt_yday 56 / auct_ratio 56 / vol_ratio 50 /
  seal_rate 62 / sector 56 / zt_cnt 44 / concept 112 / turnover 50 / verdict_tx 44`；
  `tableW=752 < clientW=762`、`scrollW=762`、`overCount=0`、`lastThRight=956 ≤ wrapRight=962.3` ⇒ 无溢出、无列被挤出。
- 流通值实测：`000536→110`、`002086→78`、`600120→157`、`000545→22`（全是整数无单位）；`aucCapTxt` 单测
  `16.02→16 / 19.0→19 / 157.11→157 / 12345.6→12346 / null→'--'`，而 `fmtCap` 仍是 `16.02亿 / 19亿 / 157.11亿 / 1.23万亿 / --`。
- 行业双档实测（`hdr-sec` 激活）：表头 `行业(细) op=0 / 行业(上) op=1`，数据格同步；`002086→其他农产品加 / 农产品加工`、
  `002642→IT服务 / IT服务`、`000536→面板 / 光学光电子`。
- 行业(上) 单击排序实测：首点后顺序 `IT服务, IT服务, 自动化设备, 自动化设备, 专用设备, 养殖业` ⇒ 确实按上级名排序。
- 实体涨幅排序实测：`8.17 → 7.91 → 7.58 → 5.26 → 5.01 → 4.55`（严格降序），
  同一批行的竞价涨幅是 `1.66 / 2.02 / 1.59 / 4.50 / 4.73 / 5.26`（**乱序**）⇒ 证明没有串到 `auct_pct`。
- 深/浅主题截图各一张，表头与数据两档同步切换。

## 教训

**「加了一个排序键」不等于「排序能用到它」** —— 必须确认这个键在 `rows.sort()` **之前**就已经存在于行对象上。
v2.441 第一版把 `sector_par` / `body_pct` 写在渲染循环里，排序读到全是 `undefined`，
表现是「点表头完全没反应」，靠「排序后取前 6 行看具体值」才抓出来（只看 `sortCol` 是查不出的）。

---

# v2.440 — 2026-12-04 「昨额(万)」改名「昨竞额(万)」+ 再两组「长按 1 秒」切档

## 改的是什么

用户 m20656 三条：

1. 竞价打板的「昨额(万)」**改名「昨竞额(万)」** —— 原名容易被理解成「昨日全天成交额」，实际只是**昨日 9:25 集合竞价那一笔**。
2. 该列**长按 1 秒**在「昨竞额(万) ⇄ 今竞额(万)」之间切换（今竞额 = 今日 9:25 竞价那一笔），**单击排序不变**，且切到哪一档就按哪一档排序。
3. 「代码」表头**长按 1 秒**切「流通值」（流通市值，亿元），同样单击按当前档排序。

## 为什么用长按而不是单击

单击已经被排序占用了（`sortTable('auct_amt_yday')` / `sortTable('code')`）。长按 1 秒切档、单击排序，两者互不干扰 ——
与 v2.432 的「竞价涨幅 ⇄ 实体涨幅」、v2.428 的「封板率 ⇄ 昨总额」「换手 ⇄ 乖离率」完全同一套范式。

## 改法

- 新增两套 CSS `body.hdr-am`（昨竞额/今竞额）、`body.hdr-cd`（代码/流通值），各 8 条 opacity 规则 + 居中 2 条，
  与既有 `hdr-et / hdr-sl / hdr-tb / hdr-ty` 同构 —— 纯 CSS 切 opacity，**不重画表格**，不打断滚动与选中行。
- 这两列原来是单值（没有 `.hdr-swap`），数据格一并补 `<span class="hdr-swap">` + 两个 `<i>`。
- 状态机 `AUC_AMT_SIDE`（'yday'|'now'）、`AUC_CD_SIDE`（'code'|'cap'），
  localStorage 键 `qt_auc_amt_side` / `qt_auc_cd_side`，刷新后保持。
- `_lpAmtDown/Up/Click`、`_lpCdDown/Up/Click`：mousedown 起 1000ms 定时器，到点翻转并置 `*_Fired`；
  随后的 click 看到这个标志就把这次单击吞掉（否则长按会「先切档又排一次序」）。
- 单击排序按当前档走：`_lpAmtClick` → `sortTable(AUC_AMT_SIDE==='now'?'auct_amt':'auct_amt_yday')`；
  `_lpCdClick` → `sortTable(AUC_CD_SIDE==='cap'?'mcap_f':'code')`。
- 两档共用一个浮窗（内容同时给出两个值），切档时不用就地改 `data-bs-tip`，避免浮窗不同步。
- 列宽：这两列换双档后每列会胀 8~12px，14 列会顶出窗口。`th` 的 width 同步收紧
  （`auct_amt_yday` 52→54、`code` 52→50），`.hdr-swap` 的 `min-width` 按最长那一档单独登记
  （`auct_amt_yday` 46、`code` 44），不再吃全局 54px。

## 实测

| 场景 | 结果 |
|---|---|
| 表头 13 列 | `竞价涨幅/实体涨幅`、`代码/流通值`、`简称`、`涨幅`、`昨竞额(万)/今竞额(万)`、`竞总比/竞昨比`、`量比`、`封板率/昨总额(亿)`、`行业`、`梯队`、`概念`、`换手/乖离率`、`结论/类型` |
| 长按同时切两组 | `body="hdr-am hdr-cd"`、`side=[now,cap]`、th 与 td 的 opacity 全部 `0/1` |
| 单击（now 档） | 按今竞额降序 → 再点升序，`28014 → 13972 → 7271 → 7206` |
| 长按切回 yday 后再点 | 按昨竞额降序，`12092 → 7156 → 5085 → 5082` |
| 代码/流通值 | cap 档按流通值降序 `155.01亿 → 138.75亿 → 135.83亿`；切回 code 档后恢复按代码 |
| 刷新保持 | `localStorage` 与 `AUC_*_SIDE` 均正确恢复，body 类同步 |
| 列宽 | 参考块收起时 `clientW=762 / scrollW=762`，溢出 0；「类型」列右边界 958.3 ≤ wrap 右 962.3 |
| 一字板参考表 | 表头也同步改名「昨竞额(万)」，tip = 「只算开盘那一下，不是昨日全天成交额」 |
| 参考块收起 vs 展开 | 展开时多一根纵向滚动条 → `clientW` 752 / `scrollW` 758（溢出 6px，被 `overflow-x:hidden` 裁掉），收起即消失；这是滚动条宽度，不是列宽超限 |

## 教训

`terminal.html` 里同一段中文表头在**参考表**和**主表**各出现一次（`昨额(万)</th>`、`var ayTip='昨额(万)...'`），
定位必须靠行号或更长的唯一上下文，**不能用 `s.count(sub)==1` 断言**。本轮为此连跑 5 个补丁脚本才落盘。

# v2.439 — 2026-12-04 竞价打板「谨慎」上沿：9.8% → 涨停价（并修掉一整条漏判路径）

用户原话（m20453）：「**可以，7%以上，涨停价以下的列入谨慎**」

## 改的是什么

旧口径「谨慎」是 `7% < 竞价涨幅 < 9.8%` 一个硬编码开区间。两个毛病：

1. **9.8%~涨停价 这一段没人管** —— 判据上沿写死 9.8，而主板涨停价换算成涨幅常常是
   9.97%、10.03%、10.11%（取决于昨收的小数位），于是 9.8~10.x 这一小段既不够「谨慎」
   也不算「参考」，整段漏进「观察」。
2. **漏判还分两条路** —— 更严重的是 `judge_verdicts()` 里 `_in_caut()` 只写在
   `A/B/C` 三个分组分支内，「**昨天额和量比两个条件都不满足**」的票走 `else` 直接判
   「观察」，**根本不看涨幅**。只要一只票不满足任何分组，竞价 9.9% 也照样是观察。

实测证据（15 个归档 / 531 行）：

| 口径 | 只数 | 胜率 | 均 | 中位 |
|---|---|---|---|---|
| 旧（7%~9.8%，且必须在 A/B/C 组内） | 31 | 64.5% | −1.92% | +0.84% |
| 新（>7% 且未涨停，不分分组） | 63 | 60.3% | −1.65% | +0.78% |
| **新增进来的那 32 只** | 32 | 56.2% | **−1.38%** | +0.48% |

新增的 32 只里最差的几只全是原来判「观察」的：
`600405 动力源 竞价7.79% 实体-11.24%` / `603887 城地香江 9.89% / -10.95%` /
`002112 三变科技 7.33% / -7.14%` / `600728 佳都科技 9.83% / -7.00%` /
`000711 京蓝科技 7.06% / -6.81%`。
它们的共同点是**昨额低、量比低**（所以进不了 A/B/C 组），但竞价已经被抬到 7% 以上 ——
按新口径全部收进「谨慎」，不会再混在「观察」里被当成可买。

## 改法（`quant_terminal/auction_scan.py`）

1. `CAUT_HI` 从 `9.8` 改成 `None`，`_in_caut()` 只判下沿：

```python
def _in_caut(r):
    return _ap(r) > CAUT_LO
```

   **不需要真去比涨停价** —— 竞价即涨停的票在更前面的第 4 条（「参考」）就已经
   `continue` 掉了，能走到这里的必然是「7% 以上、不在涨停价上」。这样主板 10% /
   双创 20% / 北证 30% 三种幅度自动成立，双创竞价 19%（没封板）也会正确落进「谨慎」。

2. **分支结构重排**：名次先算（纯查表），「谨慎」提到分组之前统一判：

```python
if k == 'A':      rank = grp['A'].index(r) + 1
elif k == 'B':    rank = grp['B'].index(r) + 1
elif k == 'C':    rank = grp['C'].index(r) + 1
else:             rank = 0

if _in_caut(r):
    tx = '谨慎'                     # 第 1~3 条的共同例外, 不分 A/B/C/无
elif k == 'A':    tx = '主推' if rank == 1 else '推荐'
elif k == 'B':    tx = '备选' if rank == 1 else '备选*'
else:             tx = '观察'
```

3. **「参考」必须仍然排在「谨慎」之前** —— 新口径下「谨慎」没有上沿了，一字板与
   谨慎的互斥**完全靠「参考」先判并 continue**。这段顺序是本模块最脆的一处耦合，
   注释里已写明「顺序一旦颠倒，所有一字板都会被吞进谨慎」。15 个归档重判后
   「参考」96 只、「谨慎」63 只，两者零重叠，已实测确认。

## 顺带修的一处：旧缓存根本不重判（与 v2.427 同一个坑，第二次）

`server.py: _rejudge_old_auction_rows()` 有个"已经是新口径就跳过"的守卫，v2.427 那次
误判在「字段上一版就有」，这次的情况一模一样 —— 守卫条件 `prev_zt5 is not None and
prev is not None` 在 12-03 的缓存里**已经全部满足**，于是规则改了、旧缓存却直接
`return rows`，一格都不重算。

改法：新增规则版本号，随规则改动递增，守卫比版本号：

```python
# auction_scan.py
RULE_VER = 'v439'
# to_scan_rows() 落盘时写进行里
'rule_v': RULE_VER,

# server.py 守卫
_RVER = getattr(_A, 'RULE_VER', '')
if all((r.get('prev_zt5') is not None and r.get('prev') is not None
        and _RVER and r.get('rule_v') == _RVER)
       for r in rows if r.get('code')):
    return rows
```

以后**规则一改，旧行必然缺新版本号、必然重判**，不会再出现「改了看不见效果」。
重判完在内存里打上 `rule_v`，同一进程第二次请求就走守卫返回（实测 0.31s → 0.28s）。

## 验证

- `py_compile` 两个文件均通过；`auction_scan.py` 109,350 → 111,762 B，
  `server.py` 584,432 → 585,275 B，纯 LF（CR=0）
- **15 个归档全量重判**：谨慎 11 → 63 只；分布
  `观察336 / 参考96 / 谨慎63 / 备选*15 / 备选10 / 主推10 / 推荐1`（共 531 行）
- **12-03 缓存现网验证**（`/api/scan/cache?mode=auction&lines=3`，纯内存重判 0.31s）：
  `603887 城地香江 9.89% → 谨慎`（原观察）、`600728 佳都科技 9.83% → 谨慎`（原观察）、
  `002331 皖通科技 7.01% → 谨慎`（原观察）、`002527 新时达 7.37% → 谨慎`（A组红）、
  `002086 东方海洋 8.33% → 谨慎`（B组金）、`000698 沈阳化工 10.07% → 参考`（仍是紫，未被吞）
- 界面实测（深色）：三只新增谨慎显示灰色 `var(--tx3)`（无分组）、A 组红、B 组金、
  一字板紫色，与「谨慎按 vgrp 分色」的既有规则一致
- 归档文件一个字节未动（`data_archive/scan/` 16 个文件 sha256 与开工前逐一相同）

## 教训

**「规则改过之后，靠什么判断旧数据要不要重算」必须跟规则本身一起设计。**
两次栽在同一处：v2.427 是用「上一版就存在的字段」当版本标记，v2.439 是根本没加标记。
正确做法是把版本号显式写进数据行，规则变则版本变，守卫只比版本。

---

# v2.438 — 2026-12-04 个股详情页「骨架先行」：没加载完也先把标签和 `--` 摆出来

> 起因：用户 m20186 ——
> 「个股详情页面的信息，能否弄成在没有加载完成数据的时候，也提前把每项数据的名称显示出来，
> 比如成交额，换手，量比，总市值等等，没加载出来的时候显示- - 加载出来再显示数据？
> 当然这样改可能跟大盘指数，行业和概念指数的信息有冲突，你处理好。」

## 问题

点一只票之后要等两趟网络：`/api/kline`（0.3~3 秒）+ `/api/stock`（3.7~7.0 秒）。
这段时间详情区**整块是上一只票的内容**，看起来像"点了没反应"，也容易误读成"这只票的成交额是这个数"。

## 改法：把渲染拆成两半

原来 `renderStockDetail(r)` 一个函数既拼 HTML 又做副作用，只能等数据齐了才调用一次。
现在拆成：

| 函数 | 职责 |
|---|---|
| `dtlHtml(r, skel)` | 纯拼字符串，`skel=true` 时所有值位输出 `--` |
| `renderStockDetail(r)` | `dtlHtml(r, false)` + 入场动画 + 拉基本面/股东户数 |
| `dtlSkeleton(code, name)` | `dtlHtml(r, true)`，**不发任何请求**，只铺骨架 |
| `dtlSkelFail(code, msg)` | 骨架态下取数失败 → 换成红字「加载失败」 |

`selectStock()` 里在 `loadKline()` **之前**插一句：

```js
try{ dtlSkeleton(code, dtlNameOf(code)); }catch(e){}
```

`loadKline()` 完成（或失败）后走原来的路径整块覆盖，骨架自然消失。

## 三类指数的冲突怎么处理的

用户点名的"冲突"是真的存在 —— 大盘指数、行业指数、概念指数走的是**另外三段渲染代码**：

| 分支 | 位置 | 处理 |
|---|---|---|
| 大盘指数 | `loadKline()` 里 `if(d.is_index)` | 入口清 `_dtlSkel=''` |
| 行业 / 概念指数 | `loadSectorKline(kind, name)` | **函数入口**就清（不是请求成功后清） |
| 兜底简版 | `renderStockDetailMinimal()` | 入口清 |

`dtlSkeleton()` 自己也有一道闸 `dtlIsIndexCode(code)`：查 `IDX_NAMES` / `IDX_SRC` / `INDEX_SLOTS` 三层，
是指数就**根本不铺股票骨架**。

> 为什么板块那个清理必须放在函数入口：`loadSectorKline` 中间有
> `if(d._err||d.error||!d.ohlc||!d.ohlc.length){ term(...); return; }` 的早退。
> 清标记如果写在早退之后，**板块拉取失败时屏幕上会残留一只股票的骨架**，而且用户已经切到板块了。

## 修掉的三个真实缺陷

1. **基本面那行少了 `>`** —— 值被拼进了 `<span ...>` 的属性区，`<b>总市值</b>` 没被当标签。
   浏览器容错救回来了，肉眼看像"正常但样式不对"，很容易漏。锚点是文件里字面带 `"` 的那一版。
2. **`20日涨停` 在骨架里是青色** —— `zt20Col(null)` 按设计返回 `var(--cyan)`
   （扫描表里那是"还没取到"的意思），骨架态必须统一灰：`(skel?'var(--tx3)':zt20Col(r.zt20))`。
3. **`_dtlSkel` 标记残留** —— 迟到的失败回调不能把已经填好的真数据盖掉，
   `dtlSkelFail()` 先比 `_dtlSkel===bare` 才动手。

## 实测（1707×1043 真实视口）

| 场景 | 结果 |
|---|---|
| 点行瞬间 | `000698 沈阳化工 \| --% \| ¥-- \| 昨成交额 -- \| … \| 基本面 总市值-- 流通市值-- 流通股本--` |
| 4.5 秒后 | `-3.43% \| ¥4.22 \| 昨成交额 5.53亿 \| 现成交额 5.77亿 \| 昨换手 29.00% \| 现换手 15.96% \| 量比 4.36 \| 20日涨停 0次 \| …` |
| 骨架态布局 | `h=164 / clientH=163 / scrollH=163`，**溢出 0**，与填满后完全一致（不会跳高度） |
| 手动输代码 | 无简称来源时 `dtlNameOf()` 从 `scanResults` / `maMembers` 捞；都没有就只显代码 |
| 快速连点 5 只 | 末次 `003007 直真科技` 正确，无串票 |
| 骨架 → 大盘指数 | 标记清除，显示「📊 上证」 |
| 骨架 → 行业指数 | 标记清除，显示「📊 石油加工 行业指数」 |
| 骨架 → 不存在的板块 | 标记照样在入口清除，不残留 |
| 骨架 + 取数失败 | 换成「加载失败 无实时行情: SH999999」，不是一排 `--` |
| 迟到的失败回调 | 被忽略，不覆盖真数据 |
| 深浅主题 | 均 `overflow=0`，`.hl` 高亮 3 处正常 |

## 教训

**改一个函数必须先在 `s.index("function foo(")` 拿到函数起点，再在起点之后 `s.index(target, FSTART)`。**
第一版补丁用全局 `s.index("  $('stock-detail').innerHTML=h;\n")` 定位，
命中文件里更早出现的板块下钻那段，把 `renderStockDetail` 从中间切断拼到了错误位置 ——
靠 `git`/F: 副本整文件还原才救回来。

另：`terminal.html` 里引号有**两种形态**（`class="dl"` 与字面带反斜杠的 `class=\"dl\"`），
锚点如果写成三引号字符串包住那个字面反斜杠，反斜杠会被 Python 吃掉, 变成 count=0。
找到的唯一稳妥办法是**按行定位**：`split('\n')` 后找含目标文本的那一行，再在行内做 `index`。

# v2.437 — 2026-12-03 去掉涨停红光三件套 + 模拟盘当日盈亏改成 08:00 换日

> 起因：用户 m19923 ——
> 「去掉所有在股票涨停的时候对股票列表中这个股票进行红色呼吸的前端表现功能，感觉这个功能观感不是很好没什么用。
>  另外如截图"模拟交易"面板这里会显示当天的盈亏情况，但是这个盈亏会在0点之后变成0，实际上A股9点半开盘，
>  所以我想要改成早上8点才归零，凌晨依然能看到最新一个交易日的盈亏数值。」

## 一、涨停红光三件套：全部关停（保留代码，两个开关控制）

三个视觉表现原本挂在同一条判据上（`terminal.html` 的 `tierPulse(skipGlow)`）：

| 类名 | 表现 | 挂载点 |
|---|---|---|
| `zt-glow` | 整行红色呼吸（`@keyframes ztRowGlow`，2.7s） | 涨幅达涨停幅度 **或** 有连板数 |
| `lb-pulse` | 连板格文字 opacity 脉冲（`@keyframes lbPulse`，1.9s） | 连板数 ≥ 2 |
| `lb-hi` | 连板 ≥ 3 叠加 `text-shadow:0 0 6px var(--zt-glow)`，1.45s | 连板数 ≥ 3 |

改法 —— **CSS 与 `@keyframes` 一个字没删**，只加两个顶层开关：

```js
var TIER_ZT_GLOW   = false;   /* 涨停行红色呼吸 */
var TIER_LB_PULSE  = false;   /* 连板格脉冲 + 辉光 */
```

- `tr.classList.add('zt-glow')` 前加 `TIER_ZT_GLOW &&`
- 连板格分支改成 `if (TIER_LB_PULSE && lb !== null && lb >= 2) {`

⇒ 想恢复时把对应的 `false` 改回 `true` 即可，不需要改任何 CSS。
**不受影响的**：一字板参考块的紫色呼吸（`.aur-hb`，那是另一套，是你要的效果）、涨幅数字本身的红/绿染色。

实测：31 行列表里涨幅达涨停幅度的 12 行，`zt-glow` / `lb-pulse` / `lb-hi` 计数全为 0，
全表 `animationName` 集合为空；把开关改回 `true` 后立刻恢复（`ztGlow=13 / pulse=3 / hi=2`，
`2连板` 的 `animationName='lbPulse'`、`3连板` 的 `textShadow=rgba(240,64,80,.8) 0 0 6px`）；
`.aur-hb` 仍有 56 个 ⇒ 一字板紫色呼吸没被误伤。

## 二、模拟盘当日盈亏：08:00 才换日

**根因**：`server.py` 的 `/api/sim/state` 用 `datetime.now().strftime('%Y-%m-%d')` 当"今日"，
筛「今日买入/卖出记录」与「昨收」。0 点一过两条全空 ⇒ 当日盈亏立刻变 0，而 A 股 9:30 才开盘。

**改法**：新增模块级函数 `_sim_effective_date(now=None)`：

```python
def _sim_effective_date(now=None):
    now = now or datetime.now()
    d = now.date()
    if now.hour < 8:
        d = d - timedelta(days=1)          # 08:00 之前仍算前一天
    ...（再往前退，直到落在真正的交易日上；周末跳过，节假日用同花顺日历）
    return d.strftime('%Y-%m-%d')
```

日历来源是 `fuyao_limit.trading_days()`（落盘缓存 6 小时）+ `is_trading_day()`；
日历拿不到时**退回"跳过周六周日"**，绝不去猜节假日。

`/api/sim/state` 里 `today = datetime.now().strftime(...)` → `today = _sim_effective_date()`。

**时点表（实测 12 个时点全对）**：

| 现在 | 生效日 |
|---|---|
| 周三 23:50 / 周四 00:30 / 周四 07:59 | 12-03（不归零） |
| 周四 08:00 / 周四 09:30 | 12-04 |
| 周六 01:00 / 周六 10:00 / 周日 03:00 / 周日 20:00 / 周一 02:00 | 12-04（周五） |
| 周一 08:30 | 12-07（下周一） |

节假日回退也验过（日历里 19 个"工作日但休市"）：`2026-01-01 02:00 → 2025-12-31`、
`2026-02-16/17/18 02:00 → 2026-02-13`，10:00 同样正确。

**盈亏归零 bug 复现与修复对照**：

| 情形 | today | 识别到的今日买入/卖出 | day_pnl |
|---|---|---|---|
| 现在 22:5x（旧代码） | 12-03 | 买 2 笔 / 卖 3 笔 | **-2154.85** |
| **次日 00:01（旧代码）** | 12-04 | 买 0 / 卖 0 | **0.00 ← bug** |
| 次日 00:01 / 07:59（新代码） | 12-03 | 买 2 / 卖 3 | **-2154.85 保住** |
| 次日 08:00 / 周六 01:00 / 周日 20:00（新代码） | 12-04 | 买 0 / 卖 0 | 归零（预期） |

---

# v2.436 — 2026-12-03 详情页第三期：行距平衡 + 行重排 + 全数值染色

> 起因：用户 m19784 ——「底部红框区域仍然有空白区域，可以通过增加行与行之间的间隔来进行平衡（间隔要平均），
> 另外将"乖离率MA21"移动到下一行末尾…每个数据的值要染色…」

## 一、底部空白摊进行距

`.dl.g4` 的 `padding` 从 `1px 0` → **`4.5px 0`**，把底部 24px 空白平均分给 3 行。
实测 `bottomGap` **24px → 3px**，行 `top` 从 870/891/911 变 870/897/923，`overflow=0` 无滚动条。

## 二、行重排（3 行 × 4 列）

| 行 | 列1 | 列2 | 列3 | 列4 |
|---|---|---|---|---|
| 1 | 昨成交额 | 现成交额 | 昨换手 | 现换手 |
| 2 | 量比 | 20日涨停 | **行业涨跌** | **指数乖离**（原「指数MA5」改名） |
| 3 | **乖离MA5** | **乖离MA10** | **乖离MA21** | — |

MA21 从行 2 末尾挪到行 3 末尾，三种级别按「短 → 长」排列。

## 三、染色规则（回测口径：i 日收盘算 → i+1 开盘买 → i+2 开盘卖，266 万样本，基准 47.20%）

| 指标 | 染色 |
|---|---|
| 成交额(昨/现) | 与竞价打板「昨总额(亿)」同套：`<1亿 灰 / 1~2亿 淡黄 / 2~8亿 金 / ≥8亿 红` |
| 换手(昨/现) | `与竞价打板「换手」同套：<10% 灰 / 10~15% 淡黄 / 15~22% 金 / ≥22% 红` |
| **实时量比** | `<0.5 灰 / 0.5~1 淡黄 / 1~2 红 / 2~3 淡黄 / 3~5.5 橙 / ≥5.5 绿` |
| 行业涨跌 | 涨红 / 跌绿 / 平白 |
| 指数乖离 | 复用 MA5 那套 |
| 乖离 MA21 | `≤-15 红 / -15~-5 金 / 0~10 灰 / 10~20 淡黄 / ≥20 绿` |
| 乖离 MA5 | `≤-10 红 / -10~-3 金 / -3~5 灰 / 5~10 淡黄 / ≥10 绿` |
| 乖离 MA10 | `≤-15 红 / -15~-5 金 / -5~7 灰 / 7~12 淡黄 / ≥12 绿` |

**为什么实时量不用竞价量那套**：竞价量比动辄几十上百倍，实时量比通常 0.5~3。
收盘口径回测（当日量 ÷ 前 5 日均量）显示 **1.0~1.2 倍胜率最高 47.60%**，
然后单调变差，**≥8 倍只有 39.79% / 均值 -0.59%** ⇒ 参考「巨量 = 出货」，≥5.5 倍染绿、1~2 倍染红。

**为什么 MA21 没直接复用竞价打板那套**：那套把 `≥15%` 画淡黄，但 266 万样本里
`15~25% 只有 42.51% / 均值 -0.38%`、`≥25% 只有 40.94% / 均值 -0.97%`，
同色会让人误以为"高位还行" ⇒ 高位改绿（警告色）。

MA5/MA10 的单调性和 MA21 一致（越低越好）：
MA5 `≤-10%: 54.33% / +0.81%` → `≥10%: 41.95% / -0.82%`；
MA10 `≤-15%: 55.90% / +1.17%` → `≥10%: 42.48% / -0.53%`。

## 四、数字高亮 + 筹码染色

- 新增 `#stock-detail .hl{color:var(--tx0);font-weight:700}`，用于 **总市值 / 流通市值 / 流通股本 / 股东户数 / 户均** 的数字
- 新增 `dtlFocusCol(f)`：`非常集中 红 / 较集中 金 / 较分散 浅绿 / 非常分散 绿 / 其他 灰`
  （`holder_num.csv` 62,299 行里 `hold_focus` 只有这 4 种取值）

> ⚠️ 回测口径的教训：第一版用"当天收盘乖离 + 当天开盘买"，等于提前知道收盘价，
> 跑出「-99~-10 档胜率 9%、+10 档 84%」的荒谬结果。改成 i 收盘算 / i+1 开盘买 / i+2 开盘卖 后曲线才正常。

---

# v2.435 — 2026-12-03 详情页第二期：排版重做（更大字号 + 不留空白）

> 起因：用户 m19647 ——「股票详情页的布局和还要大改，我想要更大的文字，并且整个界面不要有大面积空白」

- `#stock-detail` 字号 **9px → 12px**，`padding:5px 10px 0`，`line-height:1.5`，高度 **151px → 164px**
- 数据区从「每行 3 个 span + `justify-content:space-between`」（标签贴最左、值贴最右、中间全空）
  改成 **4 列 grid**：`.dl.g4{display:grid;grid-template-columns:repeat(4,1fr);column-gap:6px}`
- 标题行独立成 `.hdr`（简称 14px / 现价 13px）
- 新增 `#stock-detail .up{color:var(--up)}` / `.dn{color:var(--dn)}`
  —— 原来 `.up/.dn` 只在 `#hd .idx`、`.mk-row .val`、`#result-table` 下定义，详情区写 `class="up"` 根本不生效

**踩坑**：`.dl` 是全局类，板块下钻（`renderMaMembers`）、指数详情、`renderStockDetailMinimal`
也用 `.dl` 但只有 2 个 span ⇒ 网格只挂在新加的 `.dl.g4` 上，`.dl` 本身保持 `flex + space-between`。

实测 5 种窗口宽度（1093/1320/1500/1707/1920）全部 0 溢出、标题单行；10 只票逐只切换无截断；
`.mod` 字号从 12px 收到 10.5px 后基本面刚好 3 行不折行。

---

# v2.434 — 2026-12-03 个股详情页大改：删掉选股模式专属字段，换成通用行情字段

> 起因：用户 m18965 ——「K线图下方的个股详情页，他的很多信息已经无法适用于所有选股模式…
>  删掉"评分""通道""距峰/信号""双止损""A股适配"这些信息…新增以下信息：成交额(昨)，成交额(现)…」

## 删除

评分 / 通道 / 距峰·信号 / 双止损 / A股适配 —— 共 5 块（切掉 2,170 字符）。
保留：股票代码、简称、涨跌幅、现价、所属行业、基本面、股东户数。

## 新增 9 项

| 字段 | 取数 |
|---|---|
| 成交额(现) | 腾讯实时 `fs[37]`（万元→亿） |
| 换手(现) | 腾讯实时 `fs[38]`（流通股本口径 %） |
| 量比 | 腾讯实时 `fs[49]` |
| 成交额(昨) | 本地 CSV 昨根：`vol(手)×100×((高+低+收)/3)` |
| 换手(昨) | `vol(手) ÷ 自由流通股本(万股)`（直接就是 %） |
| 乖离率 MA21 / MA5 / MA10 | `Indicators.bias(kline, n)[-1]` |
| 20日涨停 | `dragon.count_limit20` |
| 行业涨跌 | `_idx_pct(行业名)['pct']` |
| 指数乖离 | `ma_scan.json` 里该行业 `(close - ma['5']) / ma['5'] × 100` |

## 配套改动

1. `datasource.py:_fetch_tencent` 补两个字段：`'turnover': fs[38]`、`'vol_ratio2': fs[49]`
   （`fetch_realtime` 新浪优先，拿不到这两个值，所以详情页必须直调 `_fetch_tencent`）
2. **乖离率口径 MA20 → MA21**（`engine.py` 两处：`self.bias20 = Indicators.bias(kline_data, 21)` + docstring）
   —— 竞价打板的乖离率用的是同一个 `AShareVerifier`，所以一处改动两条链路同步生效
3. 新增接口 `/api/detail_extra`（**0.40~0.77 秒**，对比 `/api/stock` 的 3.7~7.0 秒）：
   点列表行时先用已有的行数据秒开详情，再异步补齐这 9 项
4. 竞价打板的乖离率浮窗加 MA5 / MA10 两行（`aucBiasTip`）

## 顺带修掉的两个坑

- **`sector_pct` 键名撞车**：扫描行本来就有 `sector_pct`（含义是**行业趋势强度分**，不是当日涨幅），
  前端「不存在才赋值」的逻辑会跳过 ⇒ 界面永远显示 0.00%。改名 `sec_pct` 并改成无条件覆盖。
- **`engine.pool` 里 `name` 存的是代码**：`SH601601` 的 `name` 是 `'SH601601'` 而不是「中国太保」⇒
  详情标题显示成「601601 SH601601」。仅在 `_serve_stock_detail` 的副本上按实时行情纠正，不动池子本身。

---

# v2.432 — 2026-12-03 「类型」列六档染色 + 「竞价涨幅」长按切换成「实体涨幅」

> 起因：用户 m18705 ——
> 「我想给"类型"表头的不同结果昨染色，"首板"保持现在的白色，"弱转强"改成静态彩虹色和股票简称的彩虹色一致，
> "一进二"为淡绿色，"二进三"为淡黄色，"三进四"为橙色，"四进五"以及后面更高的均为红色，也就是说红色是上限了。
> 然后给"竞价涨幅"这个表头做一个长按1秒的交互逻辑，鼠标左键长按1秒可切换成表头"实体涨幅"……」

## 一、「类型」列六档染色

原来类型那格只有两种颜色（`lianban_y>0` 金 / 其余 `--tx1`），信息密度太低。改成按 `lianban_y` 分六档：

| 类型 | `lianban_y` | 颜色 | 变量 |
|---|---|---|---|
| 首板 | 0 且非弱转强 | 白 | `--tx1` |
| 弱转强 | 0 且命中弱转强 | **静态彩虹**（与简称列同一个 `--rainbow`） | `--gold` 打底 → `@supports` 内渐变裁字 |
| 一进二 | 1 | 淡绿 | `--lgreen` |
| 二进三 | 2 | 淡黄 | `--lyellow` |
| 三进四 | 3 | 橙 | `--orange` |
| 四进五及以上 | >=4 | 红（上限） | `--red` |

弱转强的彩虹**没有新造**，复用简称列那套写法包成 `.rb-txt.on`：

```css
.rb-txt.on{font-weight:700;color:var(--gold)}
@supports((-webkit-background-clip:text) or (background-clip:text)){
  .rb-txt.on{background:var(--rainbow);-webkit-background-clip:text;background-clip:text;
             -webkit-text-fill-color:transparent;color:transparent}
}
```

`--rainbow` 是 v2.292 就定义好的同一个变量（`linear-gradient(90deg,#ff3b3b,#ff9500,#ffd60a,#34c759,#32ade6,#bf5af2,#ff3b3b)`），
所以类型列的「弱转强」和简称列的彩虹**逐像素一致**，换主题也跟着走。

## 二、「竞价涨幅」长按 1 秒 → 「实体涨幅」

### 为什么必须用长按

「竞价涨幅」这一列本来就有单击排序（高→低 / 低→高），单击是最高频操作。
如果直接用点击切换列，排序入口就没了。所以定为：**单击 = 排序，长按 1 秒 = 切档**。

实现要点（`_aucEtT` 定时器 + `_aucEtFired` 标志）：

```js
function aucEtDown(ev){ ...; _aucEtFired=false; _aucEtT=setTimeout(function(){
    _aucEtT=null; _aucEtFired=true;
    AUC_ET_SIDE=(AUC_ET_SIDE==='et')?'ap':'et';
    localStorage.setItem(AUC_ET_LS, AUC_ET_SIDE);
    hdrEtApply(); _aucSwapTip('auct_pct', AUC_ET_SIDE==='et'?aucEtTip:aucApTip);
  }, 1000); }
function aucEtUp(){ if(_aucEtT){ clearTimeout(_aucEtT); _aucEtT=null; } }
function aucEtClick(ev){ if(_aucEtFired){ _aucEtFired=false; ev.preventDefault(); ev.stopPropagation(); return false; }
  sortTable('auct_pct'); return false; }
```

- 短按（<1 秒）：`aucEtUp` 清掉定时器 → `aucEtClick` 照常走 `sortTable`
- 长按（>=1 秒）：定时器已翻转档位并置 `_aucEtFired=true` → 松开后那次 `click` 被 `preventDefault` 吞掉，**不会顺带排序**
- 鼠标移出表头也会 `aucEtUp()`，避免"按下去移走"留下悬挂定时器

### 实体涨幅怎么算

`实体涨幅 = (现价 - 开盘价) / 开盘价 × 100%`，现价高于开盘价红色、低于开盘价绿色、相等灰色。
和「竞价涨幅」（9:25 定格、全天不变）正好互补 —— 一个看你以什么价进场，一个看你进场后走成什么样。

### 老缓存没有 `open` 字段怎么办

`to_scan_rows()` 这次补了 `'open': r.get('open')`，但**历史落盘缓存里没有这个字段**（`_patch_scan_slot()` 的白名单也不含它）。
所以前端加了反推兜底：

```js
function _aucOpenOf(r){
  if(r.open!=null && +r.open>0) return +r.open;              /* 新缓存: 直接用 */
  if(r.prev!=null && r.auct_pct!=null)
    return Math.round(+r.prev*(1+(+r.auct_pct)/100)*100)/100; /* 老缓存: 昨收×(1+竞价涨幅) 反推 */
  return null;
}
```

**实测反推精度**：用 5 只票（600468 / 600505 / 603232 / 603687 / 603324）拿 `prev×(1+ap/100)` 反推的开盘价
与 K 线 CSV 里的真实 `open` 逐个比对，**差 +0.00**，实体涨幅逐只一致。

### 盘中实时重算

挂在已有的 `qcyPaint(map)` 里（和距峰、距均线、换手率同一批重画）：
拿到本次回包的实时 `v.price` → 用 `_aucOpenOf(rowMap[code])` 取开盘价 → 算 `(v.price-open)/open` 写进第 2 个 `<i>` 的 `textContent` 与 `style.color`。
不额外发请求、不额外起定时器。

### 状态记忆

`localStorage['qt_auc_et_side']` = `'ap'` | `'et'`，刷新后自动恢复上次那一档（与「竞总比/竞昨比」「封板率/昨总额」「换手/乖离率」「结论/类型」同款机制）。

## 三、顺手修掉：涨停原因浮窗挂错列

`ztReasonDecorate()` 原来是按表头文字找「涨幅」列：

```js
if((ths[i].textContent||'').indexOf('涨幅')>=0){ idx=i; break; }
```

v2.432 之前这一列是唯一的「涨幅」，所以没问题。但这轮给「竞价涨幅」也加了自己的浮窗之后暴露出问题：
**「竞价涨幅」表头也含「涨幅」二字，而且排在第 1 列**，于是 83 条涨停原因全挂在了竞价涨幅格上（26 只里有 12 只被占）。

改成按 `data-col` 精确定位：

```js
if(ths[i].getAttribute('data-col')==='change_pct'){ idx=i; break; }
```
再补一条按全文「涨幅」的回落，兼容下钻表这类没有 `data-col` 的表头。

## 实测记录

- 类型六档色值（深色）：首板 `rgb(196,196,203)` / 一进二 `rgb(156,216,174)` / 二进三 `rgb(240,220,144)` / 三进四 `rgb(240,144,48)` / 四进五+ `rgb(240,64,80)`
- 弱转强：`class="rb-txt on"`、`color: rgb(240,192,64)`、`background-image: linear-gradient(90deg, rgb(255,59,59), rgb(255,149,0), rgb(255,214,10), …)` —— 与简称列彩虹同一条
- 浅色主题六档：首板 `rgb(58,67,83)` / 一进二 `rgb(47,125,79)` / 二进三 `rgb(138,109,16)` / 三进四 橙 / 弱转强 `rgb(154,107,0)` + `rb-txt on`
- 长按链路：`before {side:'ap', body:'hdr-ty', i:['1','0']}` → 按住 1150ms → `{side:'et', body:'hdr-ty hdr-et', i:['0','1']}`，且 `sortCol/sortDir` 未被改动
- 单击：短按 220ms → 档位不变、`sortDir` 由 `-1` 变 `1` ⇒ 排序生效、互不干扰
- 刷新保持：reload 后 `AUC_ET_SIDE='et'`、`body='hdr-ty hdr-et'`、`localStorage='et'`
- 盘中重算：人为把 `603232` 的实时价改成开盘价 × 0.95 → 实体从 `-6.31%` 变 `-5.02%`、颜色转绿
- 竞价涨幅格浮窗 26/26 全部是新说明；`change_pct` 格上正确挂「涨停原因: 瞳芯半导体+GPU芯片+…」

## 教训

**同一个词出现在两个表头上时，绝不能用 `textContent.indexOf()` 定位列。** 必须用 `data-col`。
这次是「竞价涨幅」和「涨幅」同时含「涨幅」，恰好「竞价涨幅」在第 1 列、`break` 提前命中，把涨停原因的宿主劫走了 —— 而这一劫发生在**加浮窗之前是看不出来的**（那格原来没有 tip，被劫了也没现象）。

---
# v2.431 — 2026-12-02 修 v2.430 的判据错误：判的是「收盘涨停」而不是「竞价涨停」

> 起因：v2.430 上线后用户 m18428 一句话点破 ——
> 「你搞错了，你把所有现价涨停的都变成"参考"了，我说的是竞价涨幅是涨停的。」

## 错在哪

v2.430 的涨停判据第一层是 `abs(price - 涨停价) < 0.005`。

`price` 这个字段**在 `evaluate_one()` 里确实是竞价开盘价**，但
`server.py:_patch_scan_slot()` 的白名单里含 `'price'` 和 `'change_pct'`，
所以「刷一次盘中行情 → 回写落盘槽」会把它覆盖成**现价（收盘价）**。

于是「拿 `price` 比涨停价」实际判的是「**收盘涨停**」——
17 只「参考」里 10 只是收盘才封板的：

| 代码 | 名称 | 竞价涨幅 | 竞价开盘 | 涨停价 | 收盘价 | 真相 |
|---|---|---|---|---|---|---|
| 600165 | 宁科生物 | 9.75% | 3.04 | 3.05 | 3.05 | 竞价没涨停，收盘才涨停 |
| 603067 | 振华股份 | 7.73% | 21.60 | 22.06 | 22.06 | 同上 |
| 603306 | 华懋科技 | 4.93% | 45.72 | 47.93 | 47.93 | 竞价只涨 4.93% |
| 000026 | 飞亚达 | 9.92% | 26.44 | 26.46 | 26.46 | 差 2 分钱，竞价没到涨停 |
| 000504 | 南华生物 | 9.99% | 7.24 | 7.71 | 7.71 | 竞价差 6%，收盘涨停 |
| 001318 | 阳光乳业 | 4.92% | 12.59 | 13.20 | 13.20 | 竞价只涨 4.92% |
| 002076 | 星光股份 | 9.95% | 2.12 | 2.21 | 2.21 | 竞价差 4% |
| 002166 | 莱茵生物 | 9.93% | 5.92 | 6.42 | 6.42 | 竞价差 8% |
| 002457 | 青龙管业 | 10.03% | 9.52 | 10.09 | 10.09 | 竞价差 6% |
| 003029 | 吉大正元 | 9.88% | 17.33 | 18.30 | 18.30 | 竞价差 5% |

**反证**：修正后留下来的 7 只里，`603232 格尔软件` 竞价涨 9.99% = 涨停，
但**收盘价 14.55 < 涨停价 15.53** —— 它收盘根本没涨停。这正说明新判据判的是竞价，不是收盘。

## 改法

**删除 `price` 那一层，只保留 `auct_pct` 反推。**

`auct_pct` 是扫描那一刻按竞价快照算死写进缓存的，**不在 `_patch_scan_slot()` 的白名单里，
永远不会被覆盖** —— 它才是唯一可靠依据。

```python
# 主线: 用「昨收 + 竞价涨幅」反推竞价开盘价, 四舍五入到分, 再和涨停价比
if zt and _prev:
    _pv = float(r.get('auct_pct'))
    if _pv > 0:
        _imp = _prev * (1.0 + _pv / 100.0)
        _imp = math.floor(_imp * 100.0 + 0.5) / 100.0
        if abs(_imp - zt) < 0.005:
            _is_zt = True
# 兜底: 昨收拿不到时才退回「涨幅够不够涨停幅度」, 容差 ±0.20 个百分点
if (not _is_zt) and (not _prev):
    if (_ap(r) > 0) and (abs(_ap(r) - _lp) <= 0.20):
        _is_zt = True
```

兜底容差从 `>= _lp - 0.02`（只卡上界）改成 `abs(_ap - _lp) <= 0.20`（双向）：
低价股四舍五入后真实涨停的 `auct_pct` 可能只有 9.97（3.91 → 4.30 = 9.9744%），
而 2.77 → 3.05 会算成 10.11% —— 卡太死两头都会错。

## 验证

- **两档缓存重判后一致**：「参考」17 只 → **7 只**
  `600738 丽尚国潮 / 600743 华远控股 / 603007 顺景科技 / 603232 格尔软件 / 603687 大胜达 / 603739 蔚蓝生物 / 000766 通化金马`
- **用真实 K 线独立核对**（直接读 `kline_data/daily/*.csv`，判据 = `今开 == 昨收 × (1+涨停幅度)` 四舍五入）：
  54 只**逐只核对该判 100% 一致**（一致 54 / 不一致 0）；K 线真值同样是 **7 只**
- **性能**：`/api/scan/cache` 含缓存重判耗时 **0.07 秒**，无感
- 结论列其余分布不变：`观察 39 / 谨慎 3 / 备选* 3 / 备选 1 / 主推 1`

## 教训

**「哪个字段能被覆盖」必须查清楚再写判据。**
`price` / `change_pct` 会实时回写，`auct_pct` / `auct_amt` / `auct_ratio` 不会 ——
凡是要「回看当初扫描那一刻的判定」，只能用后者。
v2.430 我加注释时还特意写了「price 可能被覆盖」，却把它放在第一层当主判据、把可靠的那个放第二层，
方向刚好反了。
# v2.430 — 2026-12-02 修「一字板判不出参考」与「顶栏海外指数没行情就消失换不回来」

> 起因：用户报两件事 ——
> ① 「顺景科技和丽尚国潮开盘价是涨停价，为什么没被划到『参考』？」
> ② 「给顶栏一格换成纳指，获取不到纳指最新行情直接消失了，我都换不回来。」

---

## ① 一字板判不出「参考」

### 根因是两层，都不是判定逻辑写错

**第一层：`to_scan_rows()` 从来不下发 `prev`（昨日收盘价）。**
竞价判涨停最可靠的办法是「今开 == 涨停价」，而涨停价 = `昨收 × (1 + 涨幅上限)`。
缓存行 62 个字段里根本没有 `prev`，`judge_verdicts()` 里 `_prev = r.get('prev') or 0.0` 拿到的永远是 0，
`zt_price(code, 0)` 自然算不出东西，只能退回第三层「涨幅够不够 10%」的粗略判据。

**第二层（更隐蔽）：`price` 字段被实时价覆盖了。**
`server.py` 的 `_patch_scan_slot()` 白名单里含 `'price'` 和 `'change_pct'`，
所以「刷一次实时价 → 回写落盘槽」会把 `price` 从「竞价定格价（=今开）」改成「收盘价」。

- `600738 丽尚国潮`：12-01 收 = 开 = 涨停价 3.98 ⇒ `price` 恰好还等于开盘价，第一层判据命中
- `603007 顺景科技`：12-01 开 **4.30（=涨停价）**、收 **4.20** ⇒ `price` 已被改成 4.20，与涨停价 4.30 失配
- 而缓存里 `auct_pct` 是 **9.97 / 9.94**，比 `limit_up_pct - 0.02 = 9.98` 差 0.01 个百分点 ⇒ 第三层也过不去

⇒ 两只都落进「观察」，正是用户看到的现象。

### 改法（三层判据，从准到粗）

```python
# 第 1 层: price 还是竞价定格价时, 直接和涨停价比 (容差半分钱)
if zt and _p and abs(_p - zt) < 0.005:
    _is_zt = True
# 第 2 层: price 可能已被前端实时价回写覆盖(_patch_scan_slot 会改 price 字段),
#   这时只能用「昨收 + auct_pct」反推竞价开盘价, 再四舍五入到分去比涨停价。
#   auct_pct 是扫描那一刻算死的, 永不覆盖。
#   顺景科技 603007: prev=3.91, auct_pct=9.97 -> 3.91*1.0997=4.2999 -> 进位 4.30
#     == zt_price(3.91)=4.30 ✔  (它缓存里的 price=4.20 是收盘价, 所以第 1 层会漏)
if (not _is_zt) and zt and _prev:
    _pv = float(r.get('auct_pct'))
    _imp = math.floor(_prev * (1.0 + _pv / 100.0) * 100.0 + 0.5) / 100.0
    if abs(_imp - zt) < 0.005:
        _is_zt = True
# 第 3 层兜底: 连昨收都拿不到时, 才退回「涨幅够不够涨停幅度」(容差 0.02 个百分点)
```

同时 `to_scan_rows()` 补下发 `'prev': r.get('prev')`；
`backfill_prev_fields()` 的 need 条件从「缺 `prev_zt5`」放宽成「缺 `prev_zt5` **或** 缺 `prev`」——
v2.427 已把 `prev_zt5` 补进旧缓存，只看它会让 need 为空，`prev` 永远补不上（4 线档当时就是这样）。

### 效果（两档缓存重判后一致）

| 档位 | 缓存扫描时间 | 修前分布 | 修后分布 |
|---|---|---|---|
| 3 线 | 12-01 09:25:48 | 观察 41 / 参考 5 | **观察 29 / 参考 17** / 备选* 3 / 备选 1 / 谨慎 3 / 主推 1 |
| 4 线 | 12-01 21:45:37 | 观察 41 / 参考 5 | 同上 |

`603007 顺景科技 prev=3.91 ap=9.97` → **参考** ✔
`600738 丽尚国潮 prev=3.62 ap=9.94` → **参考** ✔

---

## ② 顶栏海外指数没行情就整格消失

### 根因也是两层

**第一层：`netv4` 强制 IPv4 会把东财 push2/push2his 直接掐断。**

`overseas_index._http()` 用 `urllib.request.urlopen()`，Windows 上会读注册表走系统代理，
所以 v2.430 之前先加了空 `ProxyHandler({})`。但**只加空 ProxyHandler 不够** —— 本机全局装了 `netv4`
（强制 IPv4），而东财 push2 对 IPv4 是拒绝的。A/B 实测（同一 URL）：

| 解析方式 | 结果 |
|---|---|
| 系统默认（双栈，自动挑 v6） | OK 0.09~0.15 秒 / 138 B × 3 |
| `netv4.install()` 强制 IPv4 | `Remote end closed connection without response` × 3 |
| 强制 IPv6 | OK 0.11~0.15 秒 / 138 B × 3 |

单地址 TCP 连通性两种都通（v4 43.144.251.121、v6 2408:4003:1046:... 都能秒连 80 端口），
⇒ 是**服务端按 IP 版本拒绝**，不是本机网络。`net.open_url()`（v4 直连 → 回退代理）也全部失败，
因为 SSR 代理只走 v4。

对照：`qt.gtimg.cn` 三种方式都通；`hq.sinajs.cn` 双栈与 v4 都要 Referer。

**改法**：请求期间临时恢复双栈解析，请求完再装回去：

```python
import socket as _sk
_saved = _sk.getaddrinfo
try:
    from quant_terminal import netv4 as _n4
    if _n4 is not None and _n4.is_installed():
        _sk.getaddrinfo = _n4._orig_getaddrinfo
    _op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    r = _op.open(req, timeout=timeout or _TIMEOUT)
finally:
    _sk.getaddrinfo = _saved
```

**第二层（前端）：`renderIndices()` 里 `if(!v) continue;`。**
拿不到行情就整格不渲染 ⇒ 顶栏从 7 格变 6 格。而右键菜单是绑在**被跳过那个 span** 上的，
span 不存在就没有任何入口能改回来（`idxSlotPick` 存在 localStorage 里，用户自己清不掉）。

**改法**：改成占位格 —— 照样出 span、照样挂右键，只是数字显示 `--`、趋势显示「无行情」并用灰色：

```javascript
if(!v){ v={_miss:1}; }
var _ms=!!v._miss;
h += '<span class="price '+c+'">'+(_ms?'--':fmt(v.price,2))+'</span>';
h += '<small class="'+c+'">'+(_ms?'--':(fmt(v.change_pct,2)+'%'))+'</small>';
h += '<small style="color:'+(_ms?'var(--tx3)':tc)+'">'+(_ms?'无行情':(r?r.regime:''))+'</small>';
```

占位态**不写进** `_lastSentiment.indices` —— 否则「没有这只指数的行情」会被当成事实记下来，
`idxOvsTick()` 后面判断「有没有变化」时会失真。

### 效果

- `/api/idx_live` 修前 `{"ok":true,"n":5,"items":[]}`；修后 **0.28 秒 / n=5 / items=4**：
  `us.dji 道琼斯 50957.36 +0.26%` / `us.ixic 纳斯达克 24814.33 +1.37%` / `us.inx 标普500 7409.22 +0.88%` / `sg.cn00y A50期指当月连续 13042.0 +0.2%`
- `us.ndx` 仍不出现在 items 里 —— 它没有 secid（v2.409 注释：`100.NDX` 实为纳指综合，无分时源），**属正常过滤，不是失败**
- 顶栏实测：把纳指放进第 7 格 → `纳指 24815.65 1.37% 下降趋势` 正常显示
- 模拟「无行情」→ 仍是 7 格，第 7 格显示 `纳指 -- -- 无行情`（浅色主题下灰色），**右键仍能打开菜单**且里面有「● 纳指」可点选

---

## 教训

1. **判「涨停」不能只看 `price` 字段** —— 它会被实时价回写覆盖。`auct_pct` 才是扫描那一刻焊死的值。
2. **本机装了 `netv4` 就等于全局禁 IPv4**，而东财 push2/push2his 恰好只认双栈或 IPv6。
   以后任何走东财的代码，都要么临时恢复双栈，要么别在这台机器上指望 v4 能通。
3. **前端 `if(!v) continue;` 这类写法在「可交互格子」上很危险** —— 跳过渲染等于连同交互入口一起删掉。
   凡是带右键/点击的格子，缺数据时必须占位。
# v2.429 — 2026-12-02 修两个表头切换 BUG：封板率/换手切回后整列消失、「类型」列被挤出窗口

> 起因：v2.428 上线后用户报「从『昨总额(亿)』切回『封板率』，封板率和数据整列都看不见；从『乖离率』切回『换手』同样；另外『昨额(万)』和『竞总比』之间空隙偏大，最后的『类型』被挤到窗口外」。

## 两个 BUG 的根因

**① 整列消失 —— CSS 选择器没有作用域（真 BUG）**

`.hdr-swap` 是全局类。v2.292 加这组 CSS 时只有「竞总比 / 竞昨比」一对，所以直接写了：

```css
body:not(.hdr-b) .hdr-swap>i:nth-child(1){opacity:1}
body:not(.hdr-b) .hdr-swap>i:nth-child(2){opacity:0}
body.hdr-b       .hdr-swap>i:nth-child(1){opacity:0}
body.hdr-b       .hdr-swap>i:nth-child(2){opacity:1}
```

v2.425 加了「结论 / 类型」，v2.428 又加了「封板率 / 昨总额(亿)」「换手 / 乖离率」，这四条规则仍然无差别作用到**所有**双档格上。

于是 body 上没有 `hdr-b` 时，这四条把每组第 1 行压成 `opacity:1`、第 2 行压成 `opacity:0`；而那三组自己的「未选中」规则（`body:not(.hdr-sl) ...>*:nth-child(2){opacity:0}` 等）只负责压第 2 行 —— 装着 `hdr-sl` 时它反过来把第 1 行压掉，此时旧的 `body:not(.hdr-b)` 又把第 2 行压掉，两个 `<i>` 同时透明 = **整格空白，表头和数据一起消失**。

「结论 / 类型」之所以幸存，是因为它自己的规则（`body.hdr-ty ...>i:nth-child(1){opacity:0}` + `nth-child(2){opacity:1}`）恰好把该情形救回来了。

**② 「类型」被挤出 —— `min-width:54px` 一刀切**

`.hdr-swap{min-width:54px}` 当初是为「竞总比 / x695.49」定的，四组共用后就都按 54px 撑，而 canvas 实测各列真实需要宽度只有：

| 列 | 最宽表头 | 最宽数据 | 真实需要 | 原 min-width | 白占 |
|---|---|---|---|---|---|
| 竞总比 / 竞昨比 | 30 | 46 | 46 | 54 | 8 |
| 封板率 / 昨总额(亿) | 52 | 33 | 52 | 54 | 2 |
| 换手 / 乖离率 | 30 | 39 | 39 | 54 | 15 |
| 结论 / 类型 | 20 | 33 | 33 | 54 | 21 |

合计白占 44px，加上 th 的 `width` 属性偏大，表宽 778px 超过 `#tbl-wrap` 的 762px（`overflow-x:hidden`），最后一列「类型」被裁到看不见。

## 改法

**① 兜底规则去作用域，`hdr-b` 加作用域。** 保留两条无作用域的兜底（特异性只有 `(0,1,1)`，各组自己的 `(1,4,x)` 照样赢），把 `hdr-b` 那两条限定到 `auct_ratio`：

```css
.hdr-swap>i:nth-child(1){opacity:1}
.hdr-swap>i:nth-child(2){opacity:0}
body:not(.hdr-b) #result-table th[data-col="auct_ratio"] .hdr-swap>i:nth-child(1),
body:not(.hdr-b) #result-table td[data-col="auct_ratio"] .hdr-swap>i:nth-child(1){opacity:1}
/* …（其余三条同理，全部限定 auct_ratio）*/
```

这样即使以后再加双档列忘了写规则，最坏结果也只是「那一格不切换」，不会整列全瞎。**兜底只能兜底，不能替别人做主。**

**② min-width 按列下发，同时收紧 th 的 width：**

| 列 | min-width | th width |
|---|---|---|
| 竞总比 / 竞昨比 | 46 | 60 → 56 |
| 封板率 / 昨总额(亿) | 52 | 68 → 62 |
| 换手 / 乖离率 | 39 | 60 → 50 |
| 结论 / 类型 | 33 | 56 → 44 |

## 验证

**16 组合矩阵全过（2×2×2×2：竞总比×封板率×换手×结论）** —— 四列分别拨到 16 种组合，每组断言三件事：无 `0/0`（不整列空白）、每列 th 与首行 td 的 opacity 完全一致、档位与 body 类一致 ⇒ `passCount = 16/16`。

**用户报的路径实测**：切到「昨总额(亿) / 乖离率」时 `tdSeal=['0.52','1.25','7.91']`、`tdTurn=['6.03%','-0.56%','7.79%']`；切回「封板率 / 换手」后 `hdrSeal='封板率'`、`hdrTurn='换手'`、`tdSeal=['66.7%','62.5%','69.0%']`，`tdTurn` 有值 ⇒ 整列不再消失。

**布局**：`overflow=0`、`tableW=744 <= wrapW=752`、`lastColInView=true`，13 列表头与数据逐列对应无错位。

列宽前后：`封板率 68→62`、`换手 60→50`、`结论 56→44`、`竞总比 60→56`，腾出的 36px 让「类型」回到可视区。

## 一条方法论教训（写给以后的我）

**验证 `opacity` / `transition` 类改动，必须先注入 `*{transition:none !important;animation:none !important}` 再读 `getComputedStyle`。** 否则读到的是过渡起点值，会得到一堆假的「失败」。本次为此白跑了三轮：等 120ms 全 FAIL → 等 500ms 仍 7/8 FAIL → 最后才发现第 2 帧其实就已到位，只是读早了。

另外**不要用 `window.AUC_SEAL_SIDE = 'x'` 改状态** —— 这些是 IIFE 内的局部变量，不挂 window，赋值静默无效，只会让测试结果恒定不变（第 1 轮矩阵就是这个错）。状态只能靠真实 `th.click()` 驱动。

---
# v2.428 — 2026-12-02 两个表头点击切换：封板率↔昨总额(亿)、换手↔乖离率

## 用户诉求（原话）

> 我们现在的"昨额(万)"应该是"昨日竞价成交额"……没有一个专门看昨日成交额的表头，我想给"封板率"这个表头加一个点击切换成"昨总额(亿)"，显示昨日总成交额，单位为亿……表头切换之后要保存状态，下次打开或者刷新默认显示最后一次点击切换到的那个表头。
> 另外还有个"乖离率"，可以做到"换手"表头的点击切换中，"乖离率"的值也要染色……颜色从灰色-淡黄色-金色-红色的层级划分。
> 另外我们现在的换手率也有颜色层次，但你要核实一下是否是按从坏到好的变化划分的……特别低和特别高都应该是灰色。

## 改了什么

竞价打板模式下，两个表头变成可点击切换（沿用 v2.292「竞总比/竞昨比」、v2.425「结论/类型」同一套 `.hdr-swap` + body 类机制，纯 CSS 过渡、不重画表格所以不闪）：

| 表头 | 切换档 1 | 切换档 2 | localStorage |
|---|---|---|---|
| 封板率 | 封板率 | **昨总额(亿)** | `qt_auc_seal_side` |
| 换手 | 换手 | **乖离率** | `qt_auc_turn_side` |

- 四种状态的占用互不干扰：`hdr-b`（竞总比）/`hdr-ty`（结论）/`hdr-sl`（封板率）/`hdr-tb`（换手）。
- 刷新或下次打开终端，按最后一次点击的档位恢复（`hdrSealRead/hdrTurnRead` 在 boot 里跑）。
- 悬停浮窗按当前档位就地换文本（`_aucSwapTip()` 遍历 `#tbl-body tr[data-code]` 改 `data-bs-tip` —— 因为 `bsConv()` 只在启动时把 `title` 搬过去一次，之后不会再改）。

## 「昨总额(亿)」是什么、怎么染色

`prev_amt_yi` = **昨日全天成交额（亿元）**，不是竞价额。竞价额是旁边那列「昨额(万)」（`auct_amt_yday`）。

染色四档（依据 13 个交易日 328 只可买样本，今开买→次开卖）：

| 档 | 13 天胜率 | 均收益 | 颜色 |
|---|---|---|---|
| <1 亿 | 29.1% | −1.75% | 灰 `--tx3` |
| 1~2 亿 | 41.8% | −0.99% | 淡黄 `--lyellow` |
| 2~8 亿 | 44.9%~55.9% | −0.18%~+1.17% | 金 `--gold` |
| ≥8 亿 | 63.6% | +1.39% | 红 `--red` |

**如实说明局限**：7 年 39.9 万条主板样本里「昨总额越大越好」**不成立**（0~1 亿 42.67% → 30 亿+ 44.34%，均收益反而单调略降 0.25pp）。三份样本唯一一致的是「**<1 亿最差**」（13 天 29.1% / 7 年 42.67% 最低 / 2026 年 43.40% 最低）。所以高档只是倾向，不是硬信号。

悬停浮窗里同时给：昨日全天成交额、今日至今成交额（用今日换手×自由流通股本×现价反推）、今日竞价额、上面这张回测表。

## 「乖离率」重定档（原来是错的）

旧 `aucBiasCol`：`<10 灰 / 10~15 金 / >=15 红` —— 把「涨太多」当好事，与数据相反。

新四档（7 年 39.9 万条为主，13 天样本为辅）：

| 区间 | 7 年胜率 | 13 天胜率 | 颜色 |
|---|---|---|---|
| < −15% | **53.99%（最好，t=+14.94）** | 57.1% | 红 `--red` |
| −15~−5% | 44.4%~49.5% | 37.8%~45.2% | 金 `--gold` |
| −5~0% | 42.95% | 56.0% | 淡黄 `--lyellow` |
| 0~15% | **40.21%~43.4%（最差「半山腰」）** | 29.8%（5~10%） | 灰 `--tx3` |
| ≥15% | 43.0%~44.4% | 38.5%~66.7% | 淡黄 `--lyellow` |

一句话：**越低越好，0~15% 是泥潭**。

## 换手率染色核实结论：历史数据不够，保持原样

用户问「特别高是不是也不好」。查下来：

- `kline_data/daily/*.csv` 第 9 列「自由流通股本」**只有 2026-11 与 2026-12 两个月有值**（抽 300 个文件：2026-11 有 4500 行、2026-12 有 300 行，其余年份全空）⇒ 真实换手率只能覆盖 1 个月。
- 用这 1 个月算（4,517 样本）：`0~2% 21.97% → 30~45% 34.15% → ≥45% 41.18%`，**单调递增，没有「太高也不好」**。
- 改用第 8 列「流通市值」当换手代理（4,174 样本，同样只有近期）：`0~1% 21.05% → 5~8% 29.63% → 8~12% 17.69% → 12~20% 16.98%（均 −4.57%）`，**高端 8~20% 确实明显变差**。

⇒ 两套口径在高端结论相反，且都只有一个月样本。**暂不改换手染色**，等历史数据攒够再说。这一点已在答复里向用户明确。

## 顺带修的

- `aucSumHtml()`（结论浮窗）里的「昨日成交额」原来用 `pa<1 → 红`（越低越红，反的），改用 `aucPaCol()` 同款四档。
- 封板率、换手的浮窗文本提成顶层函数 `aucSealTip/aucPaTip/aucTurnTip/aucBiasTip`，切换表头时能直接复用。

## 实测

- JS 检查 24 块 / 0 失败；`terminal.html` 1,634,253 B / 纯 LF / 26,568 行。
- 点表头：`body.className` 由 `hdr-ty` → `hdr-ty hdr-sl hdr-tb`，`localStorage` 写入 `amt`/`bias`，两列 `.hdr-swap>i` 的 opacity 0.30s 后正确互换。
- **刷新后自动恢复**：重新加载 → `bootBody = "hdr-ty hdr-sl hdr-tb"`，`AUC_SEAL_SIDE='amt'`、`AUC_TURN_SIDE='bias'`，无需再点。
- **昨总额四档全部真实命中**（54 只）：灰 14 只（0.52~0.97）、淡黄 14 只（1.04~1.96）、金 17 只（2.62~7.91）、红 9 只（8.28~28.38）。
- **乖离率**：灰 33 只 / 淡黄 19 只 / 金 2 只，红色今天没有命中（全表无 < −15% 的票）；函数层边界已验证 `−30→red / −15→gold / −5→lyellow / 0→tx3 / 15→lyellow`。
- 浅色主题 `--tx3 #8b95a3 / --lyellow #8a6d10 / --gold #9a6b00 / --red #c02a38` 全部生效。
- 切到趋势模式（20）后表头 13 列无 `.hdr-swap` 残留、`#aur-ref-box` 自动 `display:none`；切回竞价正常。
- 一字板参考表的表头**没被改动**（仍是单列「封板率」「换手」），因为 `aurRefHtml()` 自己拼表头，与 `resetTableHead` 无关。
- 列宽无截断：`seal_rate`/`turnover` 两格 `scrollWidth == clientWidth == 64`，表头与数据列宽逐列一致（13/13）。

# v2.427 — 2026-12-01 修「旧缓存不重判」：v2.426 的门槛改了但界面还显示旧结果

## 现象

v2.426 发完后，用户在自己的终端（**3 线档**）刷新页面，福元医药、华润双鹤**仍然显示「弱转强」**——而 4 线档（当晚 21:45 新扫的）已经是对的。用户第一反应是「是不是改的开源版不是自用版」。

## 根因

不是版本搞错，是 `server.py` 的 `_rejudge_old_auction_rows()` 守卫条件写错了。

这个函数负责把磁盘上旧缓存的 `verdict_tx` / `type_tx` 用当前规则在内存里重算一遍（不改磁盘、不改归档）。它的跳过条件是：

```python
# 旧代码
if all(r.get('lianban_y') is not None for r in rows if r.get('code')):
    return rows          # ← 以为「有 lianban_y 就是新口径」
```

但 `lianban_y` 是 **v2.425 的 `to_scan_rows()` 就已经下发**的字段。于是：

- 3 线档缓存 = 2026-12-01 **09:25:48** 由 **v2.425** 扫出来的
- 行里有 `lianban_y` ⇒ 被判成「已是新口径」⇒ **直接 return，一次都没重判**
- 而它的 `verdict_tx` / `type_tx` 是按 v2.425 的规则写死的：弱转强门槛 **1.2**、**没有**「5 日内有过涨停」

真正的分水岭应该是 `prev_zt5`——那是 **v2.426 才新增**的字段。

## 改法

### `quant_terminal/server.py`

守卫改判 `prev_zt5`：

```python
if all(r.get('prev_zt5') is not None for r in rows if r.get('code')):
    return rows
```

并且新增一步：缺字段的旧行**从本地 K 线现场补算**，补完再重判：

```python
try:
    _A.backfill_prev_fields(rows, data_date)
except Exception:
    pass
try:
    _A.judge_verdicts(rows, log=None)
except Exception:
    return rows
```

`_rejudge_old_auction_rows()` 签名加 `data_date=None`，调用处从 `slot['auction_info']['date']` 取扫描日传进去。

「类型列判不了给 `--`」的条件也从 `lianban_y is None` 扩成 `lianban_y is None or prev_zt5 is None`。

### `quant_terminal/auction_scan.py`

新增 `backfill_prev_fields(rows, data_date=None)`：

按行里的 `code` + 扫描日，重新读本地 K 线 CSV（`read_csv_tail` + `_csv_name`，北交所走 `BZ` 前缀），用与 `evaluate_one()` **完全相同**的口径补出 6 个字段——`prev_yin` / `prev_up_vol` / `prev_vr5` / `prev_vr1` / `prev_date` / `prev_zt5`，另外 `lianban_y` 缺失时也补。

**只补空值，已有字段一律不动**（`if r.get('prev_yin') is None:` 逐个判）。返回补成功的行数。

## 实测

重启服务后逐个档位验证：

| 档位 | 缓存扫描时间 | 由谁扫的 | 补算后 `prev_zt5` | 弱转强 | 福元医药 / 华润双鹤 |
|---|---|---|---|---|---|
| 3 线 | 12-01 09:25:48 | v2.425（旧规则） | 54/54 | 仅大胜达 | 观察 · 首板 ✅ |
| 4 线 | 12-01 21:45:37 | v2.426 | 54/54 | 仅大胜达 | 观察 · 首板 ✅ |

浏览器实测（切到 3 线档 + `viewCached('auction')`）：

- `td.rainbow` 全表 1 处 = 大胜达
- `601089 福元医药`：`cls=""`，类型列「首板」，结论「观察」
- `600062 华润双鹤`：`cls=""`，类型列「首板」，结论「观察」
- `type_tx` 分布：首板 20 / 一进二 15 / 二进三 13 / 三进四 4 / **弱转强 1** / 五进六 1

## 教训

**「加了新字段」之后，守卫条件必须指向那个新字段，不能指向上一版就有的字段。** 否则旧数据会被误判成新数据，改动看着生效、实际一点没跑。

这也是 v2.426 只验证了 4 线档（新扫的）而没验证 3 线档（旧缓存）的代价——以后凡是「改判定口径」，**每个档位都要验，旧缓存那条路径尤其要看**。

---

# v2.426 — 2026-12-01 弱转强门槛 1.2 → 1.5，并新增「5 日内有过涨停」前置条件；顺带修好从 v2.392 起就一直是死的彩虹染色

## 为什么改

用户 m17012：华润双鹤、福元医药这两只「近期成交量很一般」，质疑它们是否真满足昨日的 5 日量比 ≥ 1.2。

查下来两件事：

1. **1.2 这个门槛基本等于不筛。** 2026-11-30 全市场「昨日阴线 + 昨日量超前一日」有 259 只，其中 VR5 ≥ 1.2 的有 **197 只（占全市场 3.5%）**；全市场这类票的 VR5 **中位数只有 1.35**。11-26 那天 1445 只里 ≥ 1.2 的有 362 只、中位 1.05。
2. **当初定 1.2 那天（11-26）真正涨上去的两只，VR5 分别是 2.62 和 1.59**；恰好卡在 1.2~1.3 的两只（北京科锐 1.266、创新医疗 1.289）当天都没成。

用户 m17070 定案：**门槛提到 1.5**，并且**加上「跑选股的前 5 个交易日内有过涨停」**——华润双鹤、福元医药最近一段时间没有涨停，成交量整体也低，不符合理想中的「弱转强」形态。

## 改了哪些

### 后端 `quant_terminal/auction_scan.py`

新增两个常量（放在 `AUCT_PCT_HI` 之前）：

```python
W2S_VR_MIN = 1.5         # 弱转强: 昨日 5 日量比下限
W2S_ZT_LOOKBACK = 5      # 弱转强: 昨日及之前几个交易日内必须出现过涨停
```

新增函数 `_limitup_within(hist, n=W2S_ZT_LOOKBACK)`：从 `hist` 末尾往回数 n 根，只要有一根收盘涨幅 ≥ `LIMITUP_PCT`(9.8%) 就返回 True。

`evaluate_one()` 返回值新增字段 `'prev_zt5': _limitup_within(hist, W2S_ZT_LOOKBACK)`。

`type_text()` 判据改成三条同时满足：

```python
if (r.get('prev_yin') and r.get('prev_up_vol') and r.get('prev_zt5')
        and (_v is not None and _v >= W2S_VR_MIN)):
    return '弱转强'
```

`to_scan_rows()` **补下发 6 个字段**（这一条是修 bug，见下）：

```python
'prev_yin': r.get('prev_yin'),
'prev_up_vol': r.get('prev_up_vol'),
'prev_vr5': r.get('prev_vr5'),
'prev_vr1': r.get('prev_vr1'),
'prev_date': r.get('prev_date'),
'prev_zt5': r.get('prev_zt5'),
```

### 前端 `quant_terminal/terminal.html`

- `AUC_W2S_VR` 由 `1.2` 改为 `1.5`
- `aucW2S()` 增加 `if(!r.prev_zt5) return null;`
- `aucRainbowWhy()` 增加一行「5 日内有过涨停(有涨停基因)」
- 简称列逐条件提示补一条：`5日量比 X 倍够, 但 5 个交易日内没有涨停 —— 没有涨停基因, 成交本来就清淡, 不算游资放量`

## 🔴 顺带修掉的 bug：彩虹染色从 v2.392 起就没生效过

`to_scan_rows()` 从 v2.392 至今（v2.392 / v2.393 / v2.400 / v2.410 / v2.420 / v2.424 / v2.425 逐版核对）**从未下发 `prev_yin` / `prev_up_vol` / `prev_vr5` / `prev_vr1` / `prev_date`**，而前端 `aucW2S()` 第一句就是 `if(!r.prev_yin) return null;` ⇒ 恒返回 null ⇒ 简称的彩虹染色**从来没有加到任何一只票上**。

今天 3 只 `type_tx=弱转强`（华润双鹤 / 福元医药 / 大胜达）但彩虹 0 只，就是这个原因。v2.426 补齐字段后，`td.rainbow` 首次真正出现。

## 实测

离线用真实 K 线跑 `type_text()`，9 只案例：

| 股票 | VR5 | 5日内涨停 | 判定 |
|---|---|---|---|
| 东晶电子 002199 | 2.622 | 有(11-20/11-23) | 弱转强 |
| 东方海洋 002086 | 1.587 | 有(11-20/11-23/11-24) | 弱转强 |
| 大胜达 603687 | 1.563 | 有 | 弱转强 |
| 华达科技 603358 | 2.128 | 无 | 首板（连跌通道，本就不该算） |
| 华润双鹤 600062 | 1.530 | 无 | 首板 |
| 阿科力 603722 | 1.476 | 无 | 首板 |
| 北京科锐 002350 | 1.266 | 无 | 首板 |
| 创新医疗 002173 | 1.289 | 无 | 首板 |
| 福元医药 601089 | 1.238 | 无 | 首板 |

线上扫描（2026-12-01 21:45，54 行）后浏览器实测：

- `type_tx` 分布：首板 20 / 一进二 15 / 二进三 13 / 三进四 4 / **弱转强 1** / 五进六 1
- 弱转强只命中 **大胜达 603687**（VR5 1.56 / VR1 1.58 / prev_zt5 True）
- 昨日阴线但未判弱转强的 3 只及原因：华润双鹤（5 日内无涨停）/ 丽尚国潮（VR5 1.19 < 1.5）/ 福元医药（VR5 1.24 < 1.5）
- `td.rainbow` 全表 1 处，`background-image: linear-gradient(90deg, rgb(255,59,59), rgb(255,149,0), rgb(255,214,10), ...)` ✔
- 悬停浮窗：`前一日 2026-11-30: 阴线 · 5日量比 1.56 倍 >= 1.5, 昨日量是前一日的 1.58 倍, 5 日内有涨停 → 弱转强/超预期, 简称彩虹`
- 深浅主题均正常

## 注意

`to_scan_rows()` 的产物就是归档 rows，所以**从 v2.426 起的归档会多带这 6 个字段**。历史归档不动、回测口径按各自当时的字段走。

---

# v2.425 — 2026-12-01 竞价打板：「结论」判定改口径 + 新增「类型」列 + 一字板参考默认收起

## 一、一字板参考列表改成默认始终收起

改前：跑完选股自动展开，切列表再切回来还会重新展开。
改后：**默认永远收起**，只显示一行摘要 + `▾ 展开参考 (N只)` 按钮；点按钮才展开，
切到别的列表再切回、或重新跑一次选股，都会回到收起状态。
（收起时紫色呼吸染色与概念排序仍然生效，不受影响。）

- `terminal.html`：`window._aurCollapsed` 初值 `false` → `true`
- `aurSetRefs()` 末尾强制重置 `_aurCollapsed = true; _aurMore = false;`
  —— 保证「新扫描结果载入」和「从落盘缓存载入」两条路都回到收起。

## 二、修 BUG：板块下钻列表还顶着「一字板参考」

改前：竞价打板模式下点行业/概念下钻，`#aur-ref-box` 的 HTML 残留在 DOM 里继续显示。
改后：下钻时直接清空并隐藏该区块，退出下钻回竞价列表时按当前收起状态恢复。

- 落点 `renderMaMembers()` 开头（`boardFilterSync()` 之后）
- 没有改 `aurOn()` —— 它被 `aurHitSector/aurHitConcept` 复用，改它会连带关掉紫色呼吸

## 三、「结论」表头点一下切换「结论 / 类型」

表头做成双行叠放，点一下切到「类型」，再点一下切回「结论」，选择记进
`localStorage['qt_auc_vcol_side']`，刷新后保持。

「类型」列取值：

| 显示 | 含义 |
|---|---|
| 首板 | 昨日没有涨停 |
| 弱转强 | 昨日也不是涨停，但**昨日成交量 > 再前一天成交量，且昨日收阴线**（阈值：5日均量比 ≥ 1.2）。**优先级高于「首板」**，满足弱转强就不再显示首板 |
| 一进二 | 昨日是首板涨停，博弈今天能否晋级二板 |
| 二进三 | 前两天都涨停 |
| 三进四 / 四进五 / … | 以此类推，不设上限 |

- 后端：`evaluate_one()` 新增 `lianban_y` 字段（从 `hist[-1]` 往前数连续涨停根数，
  涨停判据 `(close - 前收)/前收 * 100 >= LIMITUP_PCT(9.8)`）；新增 `type_text(r)` 出中文名
- 前端：`.hdr-swap` 双行 + `body.hdr-ty` 类切换 opacity，**不重画 700+ 个 DOM 节点**

## 四、「结论」判定逻辑整条重写（旧区间法作废）

### 新规则（用户口径）

先把每只票归到一个「组」（**按 A → B → C 顺序判，命中即止，不重复贴标签**）：

| 组 | 条件 |
|---|---|
| A | 昨日竞价额 > 3000 万 **且** 量比 > 30 |
| B | 不是 A，且 昨日竞价额 > 3000 万 **且** 量比 > 10 |
| C | 既不是 A 也不是 B，且「昨额 > 3000 万」与「量比 > 30」**只满足其中一个** |
| 无组 | 两个都不满足（昨额 ≤ 3000 万 且 量比 ≤ 30） |

然后**组内按竞价涨跌幅升序排名**，套下表：

| 结论 | 颜色 | 适用 |
|---|---|---|
| 参考 | 紫 `--purple` | **所有竞价涨幅为涨停的**（最高优先级，先判这个） |
| 主推 | 红 `--up` | A 组第 1 名 |
| 推荐 | 橙 `--orange` | A 组第 2 名及以后 |
| 备选 | 红 `--up` | B 组第 1 名 |
| 备选* | 橙 `--orange` | B 组第 2 名及以后 |
| 观察 | 黄 `--gold` | C 组（仅满足其一） |
| 谨慎 | A 组红 / B 组金 / C 组灰 | 上面各条里，**竞价涨幅 > 7% 且 < 9.8%** 的改判「谨慎」 |
| 观察 | 灰 `--tx2` | 以上都没提到的 |

**「淘汰」这个结论已彻底删除**，不会再出现。

### 实现位置

- `auction_scan.py` 新增常量 `AY_STRONG=3e7` / `VR_STRONG=30.0` / `VR_MID=10.0` /
  `CAUT_LO=7.0` / `CAUT_HI=9.8`
- `auction_scan.py` 新增 `judge_verdicts(rows, log)`：分组 → 组内按涨幅排名 → 写
  `verdict_tx` / `vrank` / `type_tx` / `_vgrp`
- `screen()` 之后调用它，并把 `res['buy']` / `res['note']` 同步改成新口径
  （例：`主推1 · 推荐0 · 备选1 · 备选*3 · 谨慎2 · 观察61`）
- `to_scan_rows()` 输出 `verdict_tx` / `vgrp` / `vrank` / `type_tx` / `lianban_y`
- **`verdict`（exec/watch/no）三态与 `is_valid` 保持原样**，模拟盘 `simulator.py:818`
  的口径不受影响

### 旧数据自动补判

打开终端时读的是落盘缓存，里面存的是旧口径的 `verdict_tx`（还带「淘汰」）。
`server.py` 新增 `_rejudge_old_auction_rows()`，在 `/api/scan/cache` 下发前检出
「没有 `lianban_y` 字段」的行（= 旧口径）就地重判，所以开终端不会看到「淘汰」。
`data_archive/scan/` 的历史归档**一个字节都没动**（已逐文件核对 13 个文件的 SHA-256）。

## 五、实测结果（2026-11-30 缓存 79 只）

- 结论分布：`参考 11 / 观察 61 / 备选* 3 / 谨慎 2 / 备选 1 / 主推 1`，残留「淘汰」0
- 类型分布：`一进二 61 / 二进三 12 / 首板 3 / 四进五 2 / 三进四 1`
  （11-27 那天全市场 1464 只涨停，所以「一进二」特别多是真实数据，不是判错）
- 抽查：`002872 天圣制药 主推|四进五|A组第1` / `002565 顺灏股份 备选|二进三|B组第1` /
  `603386 骏亚科技 谨慎|二进三|C组第5（灰）` / `002144 宏达高科 备选*|三进四|B组第2`
- 深色 / 浅色两套主题染色逐个核对一致
- 归档 13 个文件 SHA-256 与开工前完全一致

# v2.424 — 2026-12-01 浮窗「移开就关」：行内换格 / 移到表头一律收起

## 用户报的问题（m16060 原话）
> 所有选股模式中，当鼠标停留在股票的"代码""简称""行业"这三列表头上的时候，会有浮窗显示日K和分时，
> 但是左右移动离开这三个表头，浮窗不会关闭只是跟着鼠标移动，有点碍事，
> 我移动到别的表头列就代表我不需要再看对应的日K和分时浮窗了

## 实测发现的真实原因（和用户描述略有不同，但正是他遇到的）
浮窗其实**不是表头触发的**（13 个表头逐个悬停，`#bank-tip` 一直是 `display:none`）。
真正的原因是：**在同一条数据行里横向换格时，浮窗不收**。

```
cell0 竞价涨幅  none
cell1 603030    block  stock:603030   ← 触发
cell2 全筑股份  block  stock:603030   ← 正确（简称格也是触发格）
cell3 10.1%     block  stock:603030   ← 应关未关
cell4 6408(昨额) block  stock:603030   ← 应关未关
cell5 竞总比    block  stock:603030   ← 应关未关
...（一直到第 8 格「行业」才换成 sector）
cell8 装饰园林  block  sector:装饰园林 ← 正确
cell9 梯队      block  sector:装饰园林 ← 应关未关
cell12 淘汰     block  sector:装饰园林 ← 应关未关
```
只有**离开整行**才会收，所以它一路跟着光标跑。

## 两处根因
1. `terminal.html` 的 `mouseout` 委托：判 `if(!inSec && !inRow && ...) return;`，再看 `relatedTarget` 是否仍在
   `tr[data-code]` 里 —— **只要目标还在同一行就直接 return**，永不执行 `miniCancelSoon(); miniHide();`。
2. `terminal.html` 的 `mouseover` 委托：五个分支**每个都以 `return` 结尾**，没有兜底 else。
   落在「代码格之外、又不属于行业格」的 td 上时，走到最后一句 `if(!/^\d{6}$/.test(txt)||txt!==code)return;`
   直接返回，什么也不做 ⇒ 浮窗保持原样。

## 改法（只动两段，都是"收尾"逻辑，不碰任何触发条件）
- `mouseover` 尾巴：代码格判定改成 `if(td){ ... if(是代码格){ miniSoon(...); return; } }`，
  然后补一句兜底 —— 落在 `#result-table` 或 `#aur-ref-box` 的**任意其它格/表头**上，
  就 `miniCancelSoon(); miniHide(); return;`。
- `mouseout`：把 `rel.closest('tr[data-code]')` 从"放行条件"里删掉（行内换格不再算「还在同一块里」），
  但保留一个新例外 —— 落点如果仍是**另一种触发格**（简称格 `td[data-bs-mcap]`，或文本等于本行
  `data-code` 的代码格），就不收。这样「代码 ↔ 简称」互切时不会先收再重弹、闪一下。

## 实测（Playwright，1280 视口，逐个格真鼠标移动）
| 移到的格 | 竞价模式 | 趋势模式 | 一字板参考块 |
|---|---|---|---|
| 代码 | block `stock:603030` | block `stock:600000` | block `stock:600410` |
| 简称 | block（同图，不闪） | block | — |
| 涨幅 | **none** | **none** | **none** |
| 昨额(万) | **none** | — | — |
| 竞总比/量比/封板率 | **none** | **none** | — |
| 行业 | block `sector:装饰园林` | block `sector:股份制银行` | block `sector:IT服务` |
| 梯队 / 概念 / 换手 / 结论 | **none** | **none** | **none** |
| 任意表头 | **none** | **none** | **none** |
| 移出表格 | **none** | **none** | — |

往返也正常：代码 → 涨幅（收）→ 回到代码（重新弹 `stock:603030`）；
行业 → 梯队（收）→ 回到行业（重新弹 `sector:…`）。
`miniHide()` 会清 `_MINI.key/d/ts`，重悬停靠 `mbCached` / localStorage 秒回，不会重新闪「首次加载」。

## 改动清单
| 文件 | 变化 |
|---|---|
| `quant_terminal/terminal.html` | 1,618,114 → **1,619,279 B**（+1,165 B），纯 LF |

JS 检查：`script blocks = 24 / failed = 0`。

# v2.423 — 2026-11-30 竞价打板：「现价」列换成「昨额(万)」

## 改的是什么

竞价打板列表原来第 5 列是**现价**。现价这个字段在 9:27 那一刻几乎等于竞价涨跌幅的
换算结果（今开价），扫完之后盘中虽然会刷，但和「涨幅」列信息高度重复，实际可读性很低。

这一版把它换成 **昨额(万)** —— **昨日 9:25 集合竞价成交额**（单位万元）。

为什么是它：把 `data_archive/scan/` 里 12 个归档（2026-11-13 ~ 11-30）全部拉出来做了
分档回测。口径 = **当日开盘买、次日开盘卖**（真 T+1），一字板剔除，超额 = 减上证同期。
样本 323 行 → 剔除一字板 49 只、缺昨额 2 只，可统计 **274 只**：

| 昨日竞价额 | 只数 | 次日胜率 | 均收益 | 中位 | 超额 |
|---|---|---|---|---|---|
| >= 3000 万 | 42 | 61.9% | **+1.58%** | +4.00% | +1.33% |
| 1500~3000 万 | 16 | 43.8% | -0.49% | -1.29% | -0.08% |
| 400~1500 万 | 52 | 42.3% | -2.18% | -1.46% | -2.08% |
| 100~400 万 | 65 | 36.9% | -1.73% | -3.33% | -1.59% |
| < 100 万 | 99 | 24.2% | **-2.68%** | -3.70% | -2.34% |
| 全部 | 274 | 37.6% | -1.58% | -2.79% | -1.42% |

合并两档看得更清楚：`>=1500 万` 58 只 56.9% / +1.01%；`< 100 万` 99 只 24.2% / -2.68%
（t = -3.93，这是全表最强的单一因子）。中间的 100~1500 万 117 只 39.3% / -1.93%。

**必须说明的局限**：这 274 只看似有统计力，但只覆盖 11 个交易日，且全在 2026-11 的下跌段里，
`>=1500 万` 那一档的 t 值只有 +0.79（不显著）。所以这一列现在的定位是
「**低昨额 = 明确的负向剔除信号**」，高昨额只能算倾向，不能当买入依据。

## 怎么改的

### 前端 `quant_terminal/terminal.html`

1. 新增两个成对的纯函数（挨着 `aucBiasCol` 放）：

   - `aucAyCol(v)` —— 染色，参数是**万元**数值：
     `<100` 灰 `--tx3` / `<400` 淡绿 `--lgreen` / `<1500` 淡黄 `--lyellow` /
     `<3000` 金 `--gold` / `>=3000` 红 `--red`；`null` 也走灰。
   - `aucAyTxt(v)` —— 显示文本：`<10` 保留一位小数（否则全变成 0），
     其余一律 `Math.floor(v+1e-9)` 取整。
     **用 floor 不用 round 是故意的** —— 1499.9 必须显示 `1499` 而不是 `1500`，
     否则数字和染色档位会自相矛盾（1499.9 是淡黄，但它显示 1500 用户会以为该是金）。

2. 表头：`resetTableHead` 里原来写死 `现价` 的那一格改成按模式二选一 ——

   ```js
   var priceTh = (headMode==='auction')
     ? '<th data-col="auct_amt_yday" onclick="sortTable(\'auct_amt_yday\')" style="width:52px" title="...">昨额(万)</th>'
     : '<th data-col="price" onclick="sortTable(\'price\')" style="width:52px">现价</th>';
   ```

   其余 12 个模式（趋势主升/波段低吸/超跌反弹…）仍是「现价」，只有竞价打板变。

3. 行渲染：竞价分支里原来 `<td style="color:var(--tx2)">'+fmt(r.price,2)+'</td>` 换成

   ```js
   '<td data-col="auct_amt_yday" style="color:'+ayCol+'" title="'+escAttr(ayTip)+'">'+ayTxt+'</td>'
   ```

   并在同一处算出 `ay / ayCol / ayTxt / ayTip` 四个变量。

4. 单元格浮窗（`title`，会被 `bsConv()` 搬成 `data-bs-tip`）四行：
   昨日竞价额（万 + 亿双单位）、今日竞价额、回测三档胜率、与量比不相关（0.05）。

5. **结论浮窗 `aucSumHtml()` 同步**：原来的 `竞价金额` 一行拆成两行 ——
   `竞价金额（今）` 与 `竞价金额（昨）`，后者按同一条 `aucAyCol` 染色。
   这样同一个数字在表格和浮窗里颜色一致。

6. **实时刷价的坐标兼容**（关键，否则整张表停止刷新）：
   `qcyFindCols()` 原来要求 `pct` 列和 `price` 列**都存在**才返回坐标，缺一个就返回 `null`，
   `qcyPaint()` 直接跳过 → 竞价模式下「现价」列没了，价格就再也不刷了。
   改成只要 `pct` 在就返回，`price` 位给 `-1`；`qcyPaint()` 里 `cols.price>=0` 才去取那一格。

7. **一字板参考表也同步换列**（`aurRefRow` / `aurRefHtml`）：
   参考表注释写着「列结构对齐主表竞价 13 列」，第 5 列原来也是现价，现在一并换成
   `昨额(万)`，同款染色 + 同款浮窗。不换的话参考块和主表会错开半列，看着像错位。

### 后端 `quant_terminal/auction_scan.py`

主表那 20~40 只票的昨额早就在取了（v2.292 的「竞昨比」需要它），
但 `scan_refs()`（一字板参考名单）从来没取过 —— 参考表这一列会全是 `--`。

在 `scan_refs()` 出循环后补一小段：

```python
_tmp = [a for a in out if a.get('_yday_date')]
if _tmp:
    with ThreadPoolExecutor(max_workers=16) as ex:
        _pairs = list(ex.map(_one_ref, _tmp))     # 调 fetch_auction_bar(code, yday_date)
    ...
    a['auct_amt_yday'] = round(_ay, 0)
    a['auct_ratio_yy'] = round(_an / _ay, 2)
for a in out:
    a.pop('_yday_date', None)
```

- 每只票的「上一根 K 线的日期」在循环里顺手挂在 `_yday_date` 上，出循环**统一并发取**，
  不在主循环里串行打接口。
- 参考票通常 10~21 只，16 线程并发，实测 21 只全取到、`scan_refs()` 整体 1.6 秒
  （腾讯 `day/query` 每只约 0.15~0.3 秒，串行会拖到 4~6 秒）。
- 拿不到写 `None`（前端显示 `--`），**绝不写 0** —— 0 会被读成「昨日竞价额是 0」。
- 取完 `pop` 掉临时键，保证下发给前端的行结构干净。

## 实测

- 分档边界：`9.9→"9.9"` 灰 / `10→"10"` 灰 / `99.9→"99"` 灰 / `100→"100"` 淡绿 /
  `399.9→"399"` 淡绿 / `400→"400"` 淡黄 / `1499.9→"1499"` 淡黄 / `1500→"1500"` 金 /
  `2999.9→"2999"` 金 / `3000→"3000"` 红 —— 全部符合。
- 真实扫描（2026-11-30 22:10，4 线档）：参考名单 21 只、**21/21 都取到昨额**，
  主表 `total_results=79` 不变、`auction_refs=21` 不变。
- 表头切换：竞价模式 `昨额(万)`，切到趋势反转/均线粘合仍是 `现价`，切回来正确。
- 点表头排序：按昨额降序首 5 行 `12274 / 7409 / 6849 / 6409 / 5111` 正确。
- 深浅两主题都取过色（浅色 `lgreen #2f7d4f` / `lyellow #8a6d10` / `gold #9a6b00`）。
- 归档零污染复验：`data_archive/scan/` 13 个文件哈希与改动前逐一相同，一个字节没动。
- **档位槽位分离**：`/api/scan/cache` 是按「均线档位」分槽的。切到 3 线档（`lines=3`）
  看到参考表一片 `--` 是正常的 —— 那个槽是 09:25 的旧扫描，当时 `scan_refs()` 还没取昨额；
  4 线档是刚扫的，21/21 都有值。想看满列就切 4 线档。

# v2.422 — 2026-11-30 顶栏指数条：彩虹只看前 5 格，且只染前 5 格

## 改的是什么

顶栏指数条 `#idx-bar` 的彩虹染色规则。原来的判定是「**7 格全部**处于上升趋势才彩虹，彩虹也只染处于上升趋势的格子」。现在改成：

- **只看前 5 格**：第 1~5 格全部处于上升趋势 → 起彩虹。
- **只染前 5 格**：彩虹只染第 1~5 格，第 6/7 格永远不染彩虹，即使它们也是上升趋势（仍按老规则染单指数金）。
- 第 6/7 格可以做右键替换（`sh000300` / `sz399905` 两个槽），用户换进来的指数不再影响彩虹判定。

## 怎么改的

`quant_terminal/terminal.html` 的 `renderIndices(indices, regimes)`：

1. 扫描循环里记录 INDEX_TOP7 的下标，`var _is5=(i<5);`；前 5 格分别统计「有行情的格数 `t5c`」和「处于上升趋势的格数 `t5u`」；`items.push({..., top5:_is5})`。
2. 循环后判定 `var top5AllUp=(t5c>=5 && t5u>=5);` —— 要求前 5 格**都拿到行情**且**都是上升趋势**。
3. 染色行改为 `var nmCls=(it.top5 && top5AllUp) ? ' rainbow' : ((r && r.regime==='上升趋势') ? ' gold' : '');`

原来的 `allUp` 变量保留未删（已不参与彩虹判定），避免别处引用报错。

## 四种场景实测

用注入假 regimes 的方式逐个验证（`renderIndices(s.indices, 假 regimes)`）：

| 场景 | 结果 |
|---|---|
| 7 格全上升 | `0~4 rainbow` / `5,6 gold`（后两格上升也不彩虹） |
| 仅后 2 格上升 | 全部不着色（前 5 格不升 → 无彩虹） |
| 前 4 升 + 第 5 格震荡 + 6/7 升 | `0~3 gold` / `4 none` / `5,6 gold`（前 5 格缺 1 个 → 降级为单金） |
| **前 5 全升 + 后 2 格震荡/下降** | `0~4 rainbow` / `5,6 none` ✔ 核心场景 |

当天（2026-11-30 收盘后）真实数据恰好命中最后一种：上证 / 深证成指 / 创业板指 / 科创综指 / 科创50 五格都是上升趋势，同花顺全A 下降趋势、中证500 震荡 ⇒ 页面实拍前 5 格 `animationName=idxRainbow`，后 2 格无动画。

## 改动文件

- `quant_terminal/terminal.html`（`renderIndices` 一处，+30 / −8 字符量级）

## 注意

- 彩虹动画仍走 CSS `@keyframes idxRainbow`（`terminal.html` 的 `#hd .idx .name.rainbow`）。系统若开启「减少动画」，`prefers-reduced-motion:reduce` 会把它压成固定色 —— 这是老行为，本次未动。
- 单指数「金」的规则没变：某格自己是上升趋势、但彩虹条件不满足时染金。

# v2.421 — 2026-11-30 竞价打板：竞价涨幅分档染色（按回测结论改口径）

## 改的是什么

用户 m15136「分档染色按你说的改」。

上一条（v2.420 后的回测）把 11 个归档、220 只可买样本按 1% 一档铺开算了「当日开盘买 → 次日开盘卖」的胜率，
结论与终端里原有的染色口径**正好相反**：

- 老规则（v2.295 用户 m14470 定）：`4.5%~6%` 绿加粗 / `>=7%` 红 / `1%~4.5%` 金 / `<1%` 灰
- 实测：**`3%~5%` 才是最差区间**（合并 55 只，胜率 27.3%、均 -3.83%，p=0.019~0.036 显著，82% 盘中跌破 -3%、40% 跌破 -6%）；
  `4.5%~6%` 那段的均收益只有 -0.77%，谈不上「好」

所以把**颜色**与**主推区间**解耦：主推/备选/备选* 的判定逻辑（`4.5%~6%` 按竞总比降序取前三）**一个字没动**，
只把「竞价涨幅」这一列的颜色改成与回测一致。

## 新染色规则（`aucApCol()`）

| 竞价涨幅 | 颜色 | 依据 |
|---|---|---|
| `< 1%` | 灰 | 偏低开，无优势 |
| `1% ~ 3%` | **绿** | 胜率 40.8% / 均 +0.23% / 浮盈浮亏比 1.06 —— 唯一收益为正的常规档 |
| `3% ~ 5%` | **红** | 胜率 27.3% / 均 -3.83%，显著为负 —— 最差区间 |
| `5% ~ 8%` | 中性灰 | 各档均负、无统计显著性，无优势，必须靠量比确认 |
| `>= 8%` | **金** | 超高开：9~10% 那档 80% 胜率但 n 仅 5；只有叠加量比 >=30 才是好票（7~10% + 量比>=30：72.7% / +4.52%） |

## 改动文件

- `quant_terminal/terminal.html`
  - 新增 `function aucApCol(v)`（紧跟 `aucBiasCol` 之后，与 v2.420 的 `aucVrCol`/`aucTvCol`/`aucBiasCol` 同一组）
  - 竞价打板行渲染处的 `apCol` 改为 `aucApCol(r.auct_pct)`
  - 结论列浮窗 `aucSumHtml()` 里的 `apCol` 同步改为 `aucApCol(ap)`（两处必须一致，否则表里和浮窗显示两种颜色）
  - 「竞价涨幅」表头 tooltip 补一句「颜色=回测分档（与主推区间无关）」

## 实测

- JS 检查：`script blocks = 24 / failed = 0`
- 分档边界逐个验：`null/0.5/0.99 → 灰`、`1/2.99 → 绿`、`3/4.99 → 红`、`5/7.99 → 中性`、`8/10.08/20 → 金`
- 表格实色核对（30 行）：`600229 10.08%` 金 / `002565 7.59%` 中性 / `000601 4.63%` 红 / `002077 2.81%` 绿
- 浮窗同一只票的「竞价涨幅」行颜色与表格一致
- 深色主题：绿 `#00e070` / 红 `#f04050` / 金 `#f0c040` / 中性 `#8e8e96` / 灰 `#5a5a63`
- 浅色主题：绿 `#00804f` / 红 `#c02a38` / 金 `#9a6b00` / 中性 `#5c6675` / 灰 `#8b95a3`

## 注意

- **颜色 ≠ 能不能买**。主推/备选仍由 `4.5%~6%` 那个区间决定（那是原设计的选股口径，未改）。
  这次改的只是「你一眼看到的颜色」，让它跟回测结论对齐。
- 回测样本只有 10 个交易日且全在下跌市，`1%~3%` 与 `>=8%` 都还需要更多交易日验证；
  目前唯一能确定的是 `3%~5%` 不能做 —— 所以那一段涂红。

---

# v2.420 — 2026-11-30 竞价打板：量比/换手分档染色 + 「结论」列参数汇总浮窗

## 改的是什么

用户 m14763 基于前面的胜率统计结论（量比 ≥30 的样本胜率明显更高）要求两件事：

1. **量比、换手率按档位染色**，一眼就能看出哪只是「强信号」。
2. **鼠标停在「结论」列**，弹出该票的**全部参数一览**（每参数一行），把散落在各列的数值汇总到一处；其中**乖离率**别处没显示，这次一并放出来并染色。

## 染色规则

| 列 | <10 | 10 ~ 15 | 15 ~ 20 | 20 ~ 22 | 22 ~ 30 | ≥30 |
|---|---|---|---|---|---|---|
| 量比 | 灰 | 淡黄 | 淡黄 | 金 | 金 | **红** |
| 昨/今换手 | 灰 | 淡黄 | 金 | 金 | **红** | **红** |

乖离率（只在浮窗里显示）：`<10%` 灰 / `≥10% 且 <15%` 金 / `≥15%` 红。

> 阈值来自 10 个交易日、220 个可买样本的统计：量比 ≥30 胜率 60.0%（≥60 为 68.8%）、换手 ≥22% 胜率 63.3%（唯一单调且两端拉开的因子）。样本还很小，染色只是**提示**，不是买入信号。

## 浮窗内容（14 项 + 结论行）

简称、总市值、流通值、竞价涨幅、股价、竞昨比、竞总比、量比、昨换手、今换手、竞价金额、昨日成交额、封板率、乖离率、结论。

- 数值**全部复用本轮已有的行字段**（`r.vol_ratio` / `r.turnover_y` / `r.turnover_t` / `r.bias_val` / `MCAP[bareCode(code)]` …），不重新计算、不发新请求。
- 每项的染色**沿用该参数原本在表格里的规则**（竞价涨幅 4.5~6% 绿、≥7% 红；竞昨比 ≥2 加粗红；竞总比 ≥50% 金加粗；封板率 ≥50% 绿 / <30% 红；流通值 ≥160 亿红 …）。
- 浮窗走 `#tv-tip`（HTML 浮窗），支持染色；原来的 `title` 属性已移除，避免与 `bsConv()` 的纯文本浮窗打架。

## 改动文件

- `quant_terminal/terminal.html`
  - 新增 `aucVrCol()` / `aucTvCol()` / `aucBiasCol()` 三个分档染色函数，以及 `_aucTipRows` / `_aucAmtW()` / `aucSumHtml()` / `aucSumShow()` / `aucSumMove()`
  - `renderTable()` 开头重置 `_aucTipRows`；竞价打板行渲染时按代码登记整行对象（排序、过滤后行号会变，所以按代码索引）
  - 「结论」列改挂 `onmouseenter/onmousemove/onmouseleave`

## 实测

- 量比/换手分档函数边界全部正确（9.99/10/19.99/20/29.99/30/60、9.99/10/14.99/15/21.99/22/63）。
- 39 行竞价结果逐行核对颜色：`32.56→红`、`13.21→淡黄`、`21.63→金`、`26.59%→红`、`16.96%→金`、`2.72%→灰`。
- 浮窗 31 行文本、14 个参数 + 结论行；切换排序后（首行变 002651）浮窗仍对应该行，不串档。
- 深浅主题都验证：浅色下量比红 `rgb(192,42,56)`、金 `rgb(154,107,0)`、淡黄 `rgb(138,109,16)`。
- JS 语法检查：`script blocks = 24 / failed = 0`。

# v2.419 — 2026-11-29 市场拥挤度补齐乐咕原图三样：成交额柱状图 / 50% 警戒线 / 预设周期按钮

## 改的是什么

用户 m14435 指出「市场拥挤度」只移植了主图，乐咕原页面上还有三样没做：

1. 主图下方那块 **全市总成交额柱状图**
2. **50% 拥挤度的警戒线**
3. 顶部的**预设周期按钮**：所有 / 5年 / 3年 / 2年 / 1年

## 怎么改的

### ① 成交额柱状图（不用重算，数据本来就在存档里）

`congestion.csv` 的 `tot` 列（全市场成交额，亿元）和 `top5` 列（前 5% 成交额合计）
一直存着，只是 `view()` 没往外带。这次补上 `tot` / `top5` 两个数组，
前端单独开第 2 个 `grid` 画柱，轴名「成交额(亿)」，柱宽上限 6px、青色半透明。

### ② 50% 警戒线

`series[0].markLine` 一条 `yAxis: 50` 的橙色虚线（`#d07830`，`dashed`，宽 1），
右端标签写「50%」。

🔴 关键细节：**左轴范围必须强制把 50% 包进去**。否则切到「最近 1 年」时，
拥挤度只落在 43~47 之间，`scale: true` 算出来的轴范围根本不含 50，
那条警戒线会跑到画布外面，看起来像"消失了"。

### ③ 预设周期按钮

`IDXP_CG_RANGE = [['all','所有',0], ['5y','5年',5], ['3y','3年',3], ['2y','2年',2], ['1y','1年',1]]`。
第三列是年数，0 表示全部历史。点击只改 `dataZoom` 的起点百分比（`idxpCgStartPct`），
**不切数据**——所以滑块仍能自由拖，且两条 x 轴（主图 + 柱状图）始终同步。

左轴范围也跟着选中周期走（`_from = floor(len * zStart / 100)`），窗口内才好看；
但仍强制 `min(_mn, 50)` / `max(_mx, 50)`。实测：

| 周期 | dataZoom 起点 | 左轴范围 |
|---|---|---|
| 1年 | 93.4% | 39.3 ~ 55.1 |
| 2年 | 86.9% | 29.8 ~ 55.6 |
| 3年 | 80.4% | 29.5 ~ 55.6 |
| 5年 | 67.3% | 29.5 ~ 55.6 |
| 所有 | 0% | 19.7 ~ 59.4 |

## 纵向排版

第一版用百分比（`54%` + `top:70%` + `15%`），结果主图和柱状图之间空出约 110px。
改成按像素算：

```
_h      = 画布高
_barH   = max(64, round(_h * 0.16))
_mainH  = max(120, _h - 26 - 12 - 20 - _barH - 34)
_barTop = 26 + _mainH + 12
```

850px 画布实测：主图 622px、柱状图 136px、中间只留 12px 间距。

## 改动文件

- `quant_terminal/congestion.py` —— `view()` 多带 `tot` / `top5` 两个数组
- `quant_terminal/terminal.html` —— 新增 `IDXP_CG_RLS` / `IDXP_CG_RANGE` 常量、
  `idxpCgRng()` / `idxpCgYears()` / `idxpCgStartPct()` 三个函数；
  `idxpCgPaintTabs()` 加「周期」那一组按钮；
  `idxpDrawCg()` 整个重写成双 grid（主图 + 成交额柱）+ markLine。

## 实测

- `/api/congestion` → `tot` / `top5` 各 3,692 个值，与 `pct` 一一对应
- 五个周期按钮逐个点：`dataZoom.start` = 93.4 / 86.9 / 80.4 / 67.3 / 0，左轴范围如上表
- 指数线切 上证 / 科创50 / 创业板指：右轴名与 series 名同步变
- 切到「股债利差」再切回「市场拥挤度」：周期与指数线的选择都记得住（localStorage）
- 深浅主题来回切：线色 `#f0c040` ↔ `#9a6b00`、柱色 `#00c8e0` ↔ `#006d86`，
  警戒线两套主题都用同一个 `#d07830`（够醒目又不刺眼）
- JS 检查：`script blocks = 24 / failed = 0`

## 注意

- 周期按钮**只影响显示范围**，不改 `congestion.csv` 里任何数据。
- 成交额柱状图用的是 `tot` 列，**不是** `top5`（`top5` 留给以后要做「前 5% 成交额占比」的堆叠图用）。
- 乐咕原图那条警戒线是 50%，我们跟它保持一致，没做成可配置。

---

# v2.418 — 2026-11-29 特色指标新增「市场拥挤度」（乐咕历史 + 本地自算接续）

## 改的是什么

「特色指标」页左列最上面新增一项 **「市场拥挤度」**，排在「创业板指/中证红利」等比值对之前。

指标口径：**成交额最大的前 5% 个股的成交额合计 ÷ 全市场成交额 × 100%**。
数据由后端 `quant_terminal/congestion.py` 负责，前端只做画图。

顺带删掉了「市盈率走势图」里的两项：**红利指数(000015)** 与 **中证全指(000985)**（用户点名）。

## 数据怎么来的（两段拼接）

| 段 | 区间 | 来源 | 天数 |
|---|---|---|---|
| 历史段 | 2011-09-05 ~ 2026-09-10 | 乐咕乐股网 `legulegu.com/api/stockdata/ashares-congestion` | 3642 |
| 接续段 | 2026-09-11 起 | 本地 `kline_data/daily/*.csv` 自算 | 50（截至 2026-11-27）|

合计 **3692 个交易日**。

- **乐咕那段的取法**：`GET https://legulegu.com/api/stockdata/ashares-congestion?token=<md5(今天)>`，
  但**必须先 GET 一次页面拿 cookie**（`acw_tc` / `LAAA` / `JSESSIONID`），否则 401。
  这和 `equity_bond.py` 用的是同一套机制（`http.cookiejar.CookieJar()` + `ProxyHandler({})` 直连，
  绕开系统代理）。乐咕从 2026-09-11 起把值藏成 `null`（要 VIP），所以只能取到 2026-09-10。
- **接缝精度**：接缝那天乐咕 44.33% / 本地 44.20%，只差 **0.13 个百分点**，没有台阶。
  最近 250 个交易日两边的平均绝对差 **0.19 个百分点**。
- **取整口径**：每天取 `int(round(只数 × 0.05))` 只。对比过 floor / round / ceil 三种，
  在最近 250 天 round 的 MAE 最小（0.1864），bias 也最小（+0.028），所以用 round。
- **成交额换算**：`volume` 单位是**手** ⇒ `volume × 100 × close / 1e8`（亿元）。

## 怎么改的

### 后端 `quant_terminal/congestion.py`（新增，约 430 行）

- 存档 `<kline_data>/congestion/congestion.csv`（表头 `date,pct,top5,tot,src`，纯 LF）
- `fetch_legulegu()` 失败**绝不覆盖存档**（返回 None，`refresh()` 沿用旧数据）
- `_compute_local_since(cutoff)` 只算接缝之后的日期，只读 CSV 尾部 128KB（不用全量解析 800 万行）
- `snapshot_today()` 盘中（<15:31）与周末自动跳过 —— 本地 K 线 15:31 才写完当天那根，
  早算会拿到半天数据
- `view()` 纯本地读、零网络；`_index_closes()` 把三条指数线按日期对齐（科创50 2020 年前为 `None`）

### 每交易日收盘后自动增量

`server.py` 的 `run_sector_refresh_auto(eod=True)`（15:35 那轮）里加了一段：
`_cgm.refresh()` → 结果单独放 `out['congestion']`。**整段包 try**，失败绝不影响板块刷新。

### 接口

`GET /api/congestion` —— `mode=view`（默认）/ `meta` / `sync`。
`sync` 当场重拉乐咕 + 补本地（约 35~40 秒），成功后写 `/api/snapshot?name=congestion` 存档
（`archive.py` 的 `_WIN_NAMES` 白名单里加了 `'congestion'`）。

### 前端

- 左列新项视觉模板与其它项完全一致（选中金底 + 左金条 + 下面一行小字「从 2011-09-05」）
- 标题右侧多一排 **「指数线 上证 / 科创50 / 创业板指」** 三颗胶囊 + 一颗「同步」按钮。
  乐咕原图只有上证一条，这里三条可切，选择记在 `localStorage: qt_idxcg_idx`
- 单图双轴：左轴拥挤度 %（金线 + 极淡金色面积），右轴指数收盘（红线，opacity 0.65）
- 切主题会重画（canvas 吃不到 CSS 变量，必须按新 `TH` 重画一遍）

## 实测

| 项 | 结果 |
|---|---|
| 接口 `/api/congestion` | `ok=True n=3692 2011-09-05 ~ 2026-11-27`，`n_lg=3642 n_local=50` |
| 接缝 | `2026-09-10 44.33%` → `2026-09-11 45.97%` |
| 三条指数线 | 上证 2478.74(2011-09-05) / 科创50 `None`(2020前) / 创业板指 883.87，2026-11-27 分别 3606.49 / 1346.25 / 2443.96 |
| 指数线切换 | `sh` → `kc50` → `cyb`，右轴名与 series 名同步变，localStorage 记住 `kc50` |
| 切走后切回 | 仍回到 `kc50`，tab 正确显示/隐藏 |
| `/api/congestion?mode=sync` | `ok=True n=3692 added=0 secs=36.2`（乐咕 760KB 整份重拉）|
| 存档 | `/api/snapshot?name=congestion` → `n=3692 2011-09-05 ~ 2026-11-27` |
| 左列顺序 | 市场拥挤度 → **从 2011-09-05** → 分隔线 → 创业板指/中证红利 → 科创综指/中证红利 → 科创50/中证红利 → 沪深300头部 → 股债利差×3 → 市盈率×9 |
| 市盈率项数 | 11 → **9**（000015 红利指数 / 000985 中证全指 已消失）|
| JS 语法 | `script blocks = 24 / failed = 0` |

## 改动文件

| 文件 | 变化 |
|---|---|
| `quant_terminal/congestion.py` | 新增（17,209 B）|
| `quant_terminal/server.py` | +2444 字符（import / GET 路由 / eod 钩子）|
| `quant_terminal/archive.py` | +50 字符（`_WIN_NAMES` 加 `congestion`）|
| `quant_terminal/terminal.html` | +8,935 字符（左列项 / 三颗胶囊 / 画图 / 主题重画 / 删市盈率两项）|
| `VERSION` | `v2.417` → `v2.418` |

## 注意

- 乐咕的历史段是**一次抓完存本地**的。上游哪天改口径不会自动跟，只有 `refresh()` 每次重拉才发现。
- 本地那段只能在**有本地 K 线之后**才算得出来（2020-01-02 起）。要更早的历史只能靠乐咕。
- 乐咕从 2026-09-11 起是 VIP 隐藏区，`fetch_legulegu()` 拿到的 `congestionPercent` 是 `None`，
  代码会跳过这些行，**不会把空值写进存档**。
- 抓取全程 `ProxyHandler({})` 直连 —— 用户的 SSR 系统代理常挂，走代理会 121 秒超时。

---

# v2.417 — 2026-11-29 板块实时新增「成分股重建」（同花顺 fuyao 接口重建三张映射表）

## 改的是什么

「板块实时」窗口标题栏最右边，在「强制重算」和关闭的「✕」之间，新增一颗 **「成分股重建」** 按钮；
同时把原来那个 `⟳` 图标改成文字版 **「刷新」**。

点「成分股重建」会走同花顺 fuyao 接口，把三张映射表重建一遍：

| 文件 | 内容 | 数据来源 |
|---|---|---|
| `kline_data/industry_map.csv` | 代码 → 细分行业 | 884xxx 细分板块成分股优先；该票没有细分就用 881xxx 上级 |
| `kline_data/industry_parent.csv` | 细分行业 → 上级行业 | 用 884 成分股各自所属的 881 上级「投票」算出来 |
| `kline_data/concept_map.csv` | 代码 → 概念（`\|` 分隔） | 885/886 概念板块成分股 |

## 怎么改的

**不用重写抓取逻辑** —— `quant_terminal/fuyao_index.py` 里 `sync_maps()` 这条通道本来就在跑
（每天 11:35 由 `server.py` 的 `run_sector_refresh_auto()` 自动执行一次，实测 35~39 秒）。
这次只是给它加了一个「手动立刻跑一次」的入口：`sync_maps(force=True)`，`force` 绕过日期闸。

- **后台线程执行**：拉 722 个指数的全部成分股要 30~40 秒，同步等待浏览器会干等 ⇒
  `POST /api/board_rebuild` 立刻返回，前端每 1.5 秒轮 `/api/board_rebuild/progress` 显示进度。
- **只改写有变化的行**：`fuyao_index.py:711 _merge_map_file()` 按行增量合并 ——
  值没变的行原样保留、只替换变化行 + 追加新行，**无变化根本不落盘**（mtime 不变，缓存也不会失效）。
  所以实测「行业 改0增0 · 上级 改0增0 · 概念 改0增0」，一个字节都没动。
- **重建后清缓存**：`_map_rb_clear_caches()` 逐项 try 清 5 处 ——
  `board_rank.invalidate()` / `auction_scan._IC_CACHE['at']` / `fuyao_limit._MEM['ind']` /
  `engine._PARENT_CACHE` / `engine._sector_ma_cache_clear()`。

### 🔴 屏蔽概念不会被放回来（用户点名的硬约束）

`concept_blocklist.txt` **一个字都不动**。map 里仍然存 fuyao 的**原始概念名**（含被屏蔽的），
而终端所有读取路径都在**读取层**过名单：

```
engine.py:1178 load_industry_concept_maps()
  └─ _strip_blocked_concepts(val, bl)   # 按 | 拆词，全名精确 in 才剔除
```

所以重建不可能让屏蔽概念回到界面。为了能拿出证据，重建完成后后端会实测一遍
`_map_rb_block_audit()`，返回三个数：

- `blocked` — 名单条数（149）
- `in_file` — 现用 `concept_map.csv` 原始文本里**还带着**的屏蔽名个数（148，符合铁律：map 不动）
- `leaked` — 走 engine 读取层之后**仍然可见**的屏蔽名（**必须是空数组**）

结果直接拼进状态条：`… ✔ 屏蔽 149 条仍生效`；万一非空会显示橙色 `⚠ 屏蔽失效: xxx`。

顺手把两颗 tab 的悬停提示改对了（原来写着「概念板块 —— 351 类」，实际早就是 242 类）。

## 实测

| 项目 | 结果 |
|---|---|
| POST `/api/board_rebuild` | `{"ok":true,"started":true}` 立刻返回 |
| 进度轮询（前端 1.5 秒一次） | ① 拉取… → ② 清理内存缓存 → ③ 校验屏蔽名单 → 完成 |
| 总耗时 | **39.9 秒**（后端）/ 49.5 秒（含前端轮询间隔） |
| 三张表结果 | 行业 改0增0 · 上级 改0增0 · 概念 改17增0 |
| 清掉的缓存 | `["board_rank","auction","fuyao_limit","parent","ma"]` |
| 屏蔽自检 | `{"blocked":149,"in_file":148,"leaked":[]}` ✔ |
| 板块数（行业 上级/细分） | **90 / 257**（不变） |
| 板块数（概念） | **242**（不回流，屏蔽前是 390） |
| 抽查屏蔽词 | DeepSeek概念 / 烟草 / 污水处理 / 猴痘概念 / 大豆 / PPP概念 / 数字孪生 / 冷链物流 —— 全部 **0 命中** |
| 按钮位置 | 刷新(l=1560) → 成分股重建(l=1602,w=67) → ✕(l=1677)，间距各 8px |
| 「刷新」按钮 | 仍能强制重算，实测 12.4 秒返回 257 个板块 |

## 改动文件

- `quant_terminal/server.py` — 新增 `MAP_RB_STATE` / `MAP_RB_LOCK` / `_map_rb_clear_caches()` /
  `_map_rb_block_audit()` / `_map_rb_summary()` / `_do_map_rebuild()`；新增 POST `/api/board_rebuild`、
  GET `/api/board_rebuild/progress` 两条路由（插在 `_up_zip_guard()` 之前，不动任何既有函数）
- `quant_terminal/terminal.html` — 标题栏按钮（`⟳` → `刷新`，新增 `#board-rb-btn`）；
  新增 `boardRbTimer` + `async function boardRebuild()`（插在 `boardRefresh()` 之后）

## 注意

- 重建过程中按钮会禁用并显示「重建中…」，状态条实时显示阶段与已用秒数。
- 同花顺 fuyao 未配置 Key 时，点按钮会直接红字报「未配置同花顺 API Key」。
- 同一天重复点不会因为日期闸被跳过 —— 按钮走的是 `force=True`。

---

## v2.416 — 2026-11-29

### 改的是什么
概念屏蔽名单第三批：用户报 47 个序号，再屏蔽 47 个概念。终端可见概念 **289 → 242** 个，屏蔽总数 **102 → 149** 个。

### 怎么改的
往 `quant_terminal/concept_blocklist.txt` 追加「档6 (47)」，其余一个字没改（读取层仍是全名精确匹配，绝不子串）。
- 生效路径：`engine.py:1115 load_concept_blocklist()` 按 mtime 失效缓存 → `engine.py:1169` 在 `load_industry_concept_maps()` 里过滤 ⇒ **改 txt 即全链路生效，免重启、不需重导 concept_map.csv**
- 判定来源同档5：桌面《概念清单289_用于判断.txt》人工遍览，不含统计判据
- 本批 47 个（按清单序号升序）：
  13 污水处理 / 15 冷链物流 / 18 可降解塑料 / 24 数字孪生 / 25 PPP概念 / 27 食品安全 / 32 固废处理 / 34 消毒剂 / 36 DeepSeek概念 / 40 水利 / 46 碳交易 / 52 雅下水电概念 / 74 房屋检测 / 82 露营经济 / 91 IP经济(谷子经济) / 96 无线耳机 / 98 国资云 / 100 广东自贸区 / 101 血氧仪 / 106 举牌 / 110 幽门螺杆菌概念 / 111 星闪概念 / 115 军民融合 / 116 新型城镇化 / 119 数据确权 / 120 ERP概念 / 123 ChatGPT概念 / 125 MiniLED / 129 家庭医生 / 146 一体化压铸 / 154 托育服务 / 156 猴痘概念 / 157 阿尔茨海默概念 / 174 电子身份证 / 177 肝炎概念 / 182 毛发医疗 / 198 期货概念 / 209 网约车 / 210 EDR概念 / 211 大豆 / 222 信托概念 / 223 动物疫苗 / 230 DRG/DIP / 231 拼多多概念 / 252 青蒿素 / 258 玉米 / 266 租售同权

### 桌面清单也更新了
`C:\Users\89302\Desktop\概念清单242_用于判断.txt`（25,508 B）—— 已屏蔽的 47 个已剔除，**编号从 1 重新排**，分档 A~F 按 top10 次数重算。旧文件改名为 `_旧版_概念清单289_20261124.txt` 留档。

### 校验（全绿）
- `load_concept_blocklist()` = **149 条**；`load_industry_concept_maps()` 聚合可见概念 = **242 个**
- 47 个新屏蔽词仍可见的 = **0 个**
- 桌面新清单 242 条 **与引擎可见概念集合完全一致**（双向 diff 都为空）
- 概念趋势四档 `/api/concept_ma?lines=4|5|6` 全部 **total=242**
- 浏览器 `CON_META` = 242 条，47 个屏蔽词命中 0
- 竞价打板重跑：`total_results=40`、`auction_refs=11`，40 行里屏蔽词命中 **0 处**
- 抽查保留概念（人形机器人/共封装光学(CPO)/减速器/短剧游戏/AI视频/存储芯片/固态电池/钠离子电池/稀土永磁/创新药/PCB概念/光刻机/可控核聚变/商业航天/低空经济/脑机接口/液冷服务器…）全部仍可见

### 改动文件
- `quant_terminal/concept_blocklist.txt`（4,968 → 7,034 B）

## v2.415 — 2026-11-29

### 改的是什么
「市场总览 → 市场环境」页里的**日历热力图**，原来默认只显示最近 4 个月，要点右上角「展开全部月份」才看得到更早的。现在改成**默认直接展开全部月份**，想收起来再点「折叠月份」。

### 怎么改的
只改一个字段的初值（`terminal.html` 里 `REG` 对象的 `calAll`）：

```js
var REG = {open:false, page:'overview', rows:[], days:250, loading:false,
           /* v2.415 (用户 m13001): 日历热力图默认展开全部月份, 想收起再点右上角「折叠月份」 */
           chartTrend:null, chartDonut:null, calAll:true, cov:null,
```

- 渲染逻辑一个字没改：`regCalendar()` 里仍是 `var showN = REG.calAll ? order.length : Math.min(4, order.length);`
- 按钮文案仍跟着状态走（展开时显示「折叠月份」）
- 折叠/展开随时可切，纯内存状态，不写 localStorage

### 实测
- 250 交易日区间（2025-11-18 ~ 2026-11-27）默认显示 **13 个月**、按钮显示「折叠月份」
- 点一下 → 4 个月 + 按钮变「展开全部月份」；再点 → 回到 13 个月
- 深浅主题各截一张，13 个月一行排满 1479px 宽，无换行、无溢出
- JS 检查：`script blocks = 24 / failed = 0`

### 改动文件
- `quant_terminal/terminal.html`（1 行初值 + 1 行注释）

## v2.414 — 2026-11-29

### 一、成交密集区改回 TSP 原样（用户 m12706 指出渐变带「脏脏的、看不清撑压线在哪」）
v2.413 的「红绿渐变底纹」废弃。改成与 TSP 完全一致的做法：**水平虚线 + 右端价位标签**。

### 二、算法（照抄 `TSP/backend/app/indicators/levels.py:62 _support_resistance`）
- 取最近 **170** 根日K（对应 TSP 接口 `days=120` → `start = end - 120*2 天` ≈ 170 个交易日）
- 价格区间 `lo=min(low)` ~ `hi=max(high)` 切 **40** 个等宽桶
- 逐日从老到新：
  1. 存量筹码全部按**当日换手率**衰减：`chips[k] *= (1 - 换手率/100)`（换手率上限钳 100%）
  2. 当日成交量按「当天 high~low 覆盖的桶」平摊：`share = V / (k_high - k_low + 1)`
- 换手率 = `当日成交量(手) / 自由流通股本(万股)`，单位上直接就是百分数；自由流通股本取自 `/api/mcap` 的 `free` 表（`MCAP_FREE`）
- 输出**最多 3 个价位**：
  - **POC** = 筹码最多的桶 → 标签「成交密集区(POC)」，强度 `strong`
  - 其余 = 筹码量**高于均值**、按筹码降序取**前 2 个** → 标签「成交密集区」，强度 `medium`

### 三、画法（照抄 `TSP/frontend/src/components/charts/ChartAnnotations.ts:146-171`）
| 项 | 值 |
|---|---|
| 颜色 | `#F97316`（TSP `LEVEL_GROUPS` 里「压力支撑」sr 组的橙色） |
| 线型 | 虚线 `dashed` |
| 线宽 | 1 |
| 整线透明度 | POC `0.7`；medium 档色值加 `D9` 后缀 + 透明度 `0.85`（TSP `strengthColor()`） |
| 标签 | 贴在该线**右端上方**，文字 = `标签 + 价位`（两位小数） |
| 标签避让 | **相距 < 12px 只保留优先级高的**（POC 优先）—— TSP 同一逻辑；线照画、只是文字不叠在一起 |

### 四、同步到窗口版 K 线日K（本次一并做，用户 m12706 明确要求）
- 窗口版顶栏在「⤢ 放大」左侧新增 **▦** 按钮（`#stk-density`），开=橙色高亮
- 窗口版日K 用同一套算法、同一套画法（`stkDensityLines(d)` 复用 `klChipsCalc` / `klDensityPrices` / `klDensityMarkData`）
- **两个开关状态各自独立记忆**：主图 `qt_kl_density`、窗口版 `qt_stk_density`

### 五、改动文件
- `quant_terminal/terminal.html`
  - 重写成交密集区整块：`klChipsCalc()`（通用筹码计算，主图与窗口版共用）、`klFreeOf()`、`klChips()`、`klBinMid()`、`klDensityPrices()`、`klDensityMarkData(prices, span, plotPx)`、`klDensityLines()`、`stkDensityLines(d)`、`togDensity()`、`stkToggleDensity()` / `stkDensitySyncBtn()`
  - `buildDrawLines()` 拆成 `buildDrawLines()`（包装：画线 + 密集区）+ `buildDrawLinesCore()`（原逻辑不动）⇒ drawChart / klShowML / 双击切画线 三条路径自动带上密集区
  - `drawChart()` 里旧的 `markArea` 挂载删除
  - `stkDrawDaily(d)` 在 markPoint 之后挂 `markLine`
  - 窗口版顶栏新增 `#stk-density` 按钮；`stkPaintHead()` 里同步按钮态
  - 主图按钮 `#btn-density` 的 title 文案改为新口径

### 六、实测
- 前端 `klChips()` 与独立 Python 复算（直接读 `kline_data/daily/SH603960.csv`、按 TSP 原式重算）**逐位一致**：
  `lo=12.03 hi=24.99 step=0.324 bins=40 free=17114.03 nz=40`，POC=**20.29**，另两条 20.62 / 19.97
- 主图 markLine 实测 3 条：`#F97316 / 0.7`（POC）、`#F97316D9 / 0.85` ×2；`markArea` 为 0
- 标签避让实测：20.62 与 19.97 距 POC 不足 12px ⇒ `label.show=false`，只显示「成交密集区(POC) 20.29」
- 三态（蜡烛 / C线 / 四线）切换后 markLine 仍是 3 条，不丢
- 关开关 → markLine 0 条、按钮取消高亮
- 窗口版日K 同样 3 条、同样只显示 POC 标签；深浅主题均正常
- `D:\AI Working\_chk286.py` → script blocks = 24 / failed = 0

## v2.413 — 2026-11-29

### 一、新增：K线「成交密集区」(筹码分布) 开关
K线工具栏在「🔓 锁定K线」和「MA5」之间新增一个 **▦** 按钮（开=橙色高亮）。打开后 K 线主图上叠一层**淡红绿渐变底纹**：
- **色相按离现价的相对位置连续过渡** —— 现价处是中性灰，越往上越红（压力区），越往下越绿（支撑区），中间没有突变分界；
- **浓度只由筹码密度决定** —— 该价位历史上换手越多，底纹越明显；
- **透明度上限 17.4%**（`KL_DEN_A0=0.022 + KL_DEN_A1=0.155`，`GAMMA=1.0`），实测最浓处也只把背景从 `rgb(24,24,27)` 提到 `rgb(38,38,42)` 量级，**不遮挡 K 线**；
- 开关状态存 `localStorage['qt_kl_density']`，刷新页面保持。

### 二、算法口径（与 TSP 一致）
照 TSP `backend/app/indicators/levels.py:62 _support_resistance(df, bins=40)` 的筹码衰减模型：
1. 取最近 **170 根**日K（`KL_DEN_DAYS`），`hi=max(high)` / `lo=min(low)`，切成 **40 个**等宽价格桶（`KL_DEN_BINS`）；
2. 逐日**从老到新**：先按当日**换手率**衰减全部存量 `chips[i] *= (1 - min(turnover,100)/100)`，再把当日成交量按 `high~low` 覆盖到的桶**平摊**进去；
3. 换手率 = `当日成交量(手) / 自由流通股本(万股)`（与 `auction_scan.py:625 turnover_pct` 同口径），股本取自 `MCAP_FREE`（`/api/mcap` 的 `free` 字段，v2.403 起有）；
4. 权重归一化到 0~1 后，**视觉上再插值细分 4 倍**（40 桶 → 160 条窄带）+ 3 点平滑，渲染成连续渐变而不是一格一格的色块。

### 三、改动文件
- `quant_terminal/terminal.html`：按钮 HTML + `#btn-density.on` CSS + `klChips()/klDensityMark()/togDensity()/klDensitySyncBtn()` + `drawChart()` 里挂 `markArea`

### 四、实测
- `klChips()` 前端结果与 Python 独立试算逐位一致（603960：`lo=12.03 hi=24.99 step=0.324 bins=40 free=17114.03`，POC=20.29）
- 603960 生成 **135 条**底纹、600030 生成 **158 条**；`maxAlpha=0.1742`、`minAlpha=0.0243`
- 关闭开关 → `markArea` 归 0；切 C线 / 4线 / 蜡烛图三态均保留底纹且切换正常
- 深色 / 浅色两套主题均已截图确认不遮挡 K 线

---

## v2.412 — 2026-11-28

### 一、这次做了什么

顶栏最后两格（沪深300 / 中证500 那两格）右键可以换指数，候选表里原来只有 A 股指数。
现在**末尾追加 4 个海外指数**：

| 代码 | 显示名 | 交易所时段（当地时间） |
|---|---|---|
| `us.dji` | 道指 | 美股 09:30–16:00 |
| `us.ixic` | 纳指 | 美股 09:30–16:00 |
| `jp.n225` | 日经 | 东京 09:00–11:30 / 12:30–15:00 |
| `kr.ks11` | 韩国 | 首尔 09:00–15:30 |

改的是 `idx_registry.SLOTS` 两个元组末尾各追加这 4 项。

### 二、盘中刷新（这是真正的缺口）

原来顶栏的刷新节奏完全跟着 **A 股状态**走：

- `terminal.html` 的 `startIndexRefresh(status)` 按 A 股状态定间隔（早盘/午盘/竞价 5 秒，午休/盘前 30 秒，**其余 10 分钟**）
- 并且有一句 `if (tradingStatus !== 'POST_MARKET' && !== 'WEEKEND' && !== 'HOLIDAY') fetchSentiment();`
  ⇒ **A 股一收盘、周末、节假日，整条 `/api/sentiment` 就不再请求了**

而道指/纳指/日经/韩国**恰好都在 A 股收盘之后才开盘**（美股 22:30 北京），
所以顶栏那格选成海外指数时，整晚都是打开页面那一刻的旧价。

**补法**：单独给「海外格」开一条轮询，走已有的 `/api/idx_live`（v2.410 加的）：

- 只对**当前顶栏两格里真的是海外指数**才启动（`IDX_SRC[code] === 'overseas'`，由 `/api/idx_slots` 新下发的 `srcs` 提供）
- 请求到的快照只覆盖那几格的 `price / change_pct`，然后重画顶栏 —— **页面其它格一个都不动**
- 间隔自适应：
  - 有市场开市 ⇒ **15 秒**
  - 全休市 ⇒ **60 秒慢探**
  - 全休市时后端 `/api/idx_live` 直接返回 `n=0` **零网络请求**（不发东财）
- 换回 A 股指数 ⇒ `idxOvsCodes()` 为空 ⇒ 定时器自动停，不会白跑
- 用 `setTimeout` 递归而不是 `setInterval`，因为间隔要在 15/60 秒之间切换

### 三、新增的接口字段

`GET /api/idx_slots` 的返回体多了 `srcs`：`{code: 'tencent'|'ths'|'em'|'overseas'}`，
前端据此判断某一格是不是海外市场，不必再硬编码代码表。

### 四、改动文件

- `quant_terminal/idx_registry.py`：`SLOTS` 两个元组各加 4 项；`slots_payload()` 加 `srcs`
- `quant_terminal/terminal.html`：新增 `IDX_SRC` + `idxOvsStart/idxOvsStop/idxOvsTick`（约 40 行），
  `idxSlotsFetch()` 存 `srcs` 并在末尾启动，`idxMenuPick()` 换完指数重启定时器，
  `window.idxOvs*` 挂载

### 五、实测

- 右键菜单从 7 项变 **11 项**，末尾 4 项分别是 道指 / 纳指 / 日经 / 韩国，每项带现价、涨跌幅、趋势词
- 选中后顶栏第 6、7 格立刻变成 `道指 50774.94 +1.18%` / `日经 58711.11 +2.11%`
- 刷新页面（F5）后仍然保持，`localStorage['qt_idx_slot_v1']` 持久化
- 全休市时定时器进入 60 秒档，一次 tick 95ms、不发网络请求
- 模拟开市（伪 `/api/idx_live` 返回改动过的价）⇒ 顶栏数字跟着变，**其它格不动**
- 换回 A 股指数 ⇒ 定时器为 `null`，确认自动停
- 悬停浮窗（前 5 个交易日）与点击打开 K 线都正常，海外代码可以直接走 `/api/kline?code=us.dji`

## v2.411 — 2026-11-28

### 一、这次做了什么

「指数一览」左列里有 5 个指数是**全英文缩写**，看不出是哪个国家：

| 改前 | 改后 | 全名（悬停可见） |
|---|---|---|
| `KOSPI` | **韩国** | 韩国KOSPI |
| `AS51` | **澳洲** | 澳大利亚标普200 |
| `DAX` | **德国** | 德国DAX30 |
| `CAC40` | **法国** | 法国CAC40 |
| `SENSEX` | **印度** | 印度孟买SENSEX |

`富时100`、`台湾`、`恒生`、`日经`、`道指`、`纳指`、`纳100`、`标普`、`A50` 本来就是中文或一眼能认出的，
没有动。

### 二、顺手给名字加了悬停浮窗

左列只有 244px 宽，两个字放不下完整的指数名（「澳大利亚标普200」根本放不进去）。
所以给每一行的名字加了 `title`，鼠标停上去显示 **全名 + 代码**，例如：

- `道指` → `道琼斯  US.DJI`
- `韩国` → `韩国KOSPI  KR.KS11`
- `印度` → `印度孟买SENSEX  IN.SENSEX`

A 股那 17 只同样受益（`上证` → `上证指数  SH000001`）。

### 三、短名登记在三处，一起改了

`idx_registry.ALL` / `idx_store.IDX_INFO` / `overseas_index.CODES` 三份表都有短名，
只改一处会出现「左列韩国、悬停 KOSPI」这种不一致 —— 已三处同步改。

### 四、实测

- `GET /api/idx_list?limit=2` → 31 行，海外 14 行短名已是 `道指/纳指/纳100/标普/恒生/日经/韩国/台湾/澳洲/富时100/德国/法国/印度/A50`
- 左列实测无截断：`韩国` 宽 50 / `澳洲` 50 / `德国` 45 / `法国` 50 / `印度` 45，`scrollWidth == clientWidth`
- 悬停浮窗实测（`data-bs-tip`，`bsConv()` 会把 `title` 自动搬过去）：
  `韩国KOSPI  KR.KS11` / `澳大利亚标普200  AU.AS51` / `德国DAX30  DE.GDAXI` /
  `法国CAC40  FR.FCHI` / `印度孟买SENSEX  IN.SENSEX` / `道琼斯  US.DJI` / `富时中国A50期货  SG.CN00Y`
- 深浅主题都截图确认

### 五、改动文件

| 文件 | 改了什么 |
|---|---|
| `quant_terminal/idx_registry.py` | 5 个 `short` 换成国家名 |
| `quant_terminal/idx_store.py` | `IDX_INFO` 同样 5 个短名 |
| `quant_terminal/overseas_index.py` | `CODES` 同样 5 个短名 |
| `quant_terminal/terminal.html` | 左列名字加 `title`（全名 + 代码） |

## v2.410 — 2026-11-28

### 一、这次做了什么

「指数一览」里那 14 个海外指数，之前只有日 K 和分时两种数据，
**但界面完全不知道它们现在开没开盘** —— 不管纽约、东京、法兰克福几点，左列都一个样，
而且停在页面上永远不刷新（数据是进入页面时拉一次的静态值）。

这一版补上两件事：

1. **每只指数名字后面标出当前交易状态**：`盘中` / `午休` / `未开` / `收盘` / `休市`
2. **有市场开着的时候，每 15 秒自动刷新一次价格和分时**；全部休市就自动停，不空转

### 二、交易时段是按各市场当地时区算的

不是按北京时间，也不是按固定偏移量 —— 用 Python 标准库 `zoneinfo` 读 IANA 时区库，
夏令时切换自动正确（纽约 EST/EDT、伦敦 GMT/BST、悉尼 AEST/AEDT）。

| 市场 | 时区 | 交易时段（当地） |
|---|---|---|
| 美股（道指/纳指/纳100/标普） | America/New_York | 09:30–16:00 |
| 恒生 | Asia/Hong_Kong | 09:30–12:00, 13:00–16:00 |
| 日经225 | Asia/Tokyo | 09:00–11:30, 12:30–15:30 |
| 韩国KOSPI | Asia/Seoul | 09:00–15:30 |
| 台湾加权 | Asia/Taipei | 09:00–13:30 |
| 澳洲AS51 | Australia/Sydney | 10:00–16:00 |
| 英国富时100 | Europe/London | 08:00–16:30 |
| 德国DAX / 法国CAC40 | Europe/Berlin / Paris | 09:00–17:30 |
| 印度SENSEX | Asia/Kolkata | 09:15–15:30 |
| 富时A50期货 | Asia/Singapore | 09:00–16:30, 17:00–次日05:15（含夜盘） |

### 三、修了一个真 bug：美股的半截日 K 会被当成收盘价写进 CSV

这是个会**永久污染历史数据**的 bug，不是显示问题。

原来「今天这根 K 线算不算已经收盘」的判断，用的是 `engine._drop_forming_today()`，
它的判据是**北京时间 15:06**（A 股收盘）。而美股 22:30 才开盘 ——
北京 22:31 时这个函数认为「早就收盘了」，于是把**刚开盘十几分钟的半截日 K**
当成收盘价写进 `kline_data/index_daily/US.DJI.csv`。

更麻烦的是增量同步 `_sync_overseas()` 只追加**日期比本地新**的行，
所以一旦写进去，这根错行**永远覆盖不掉**（同一天的不会再写第二次）。

**改法**：海外指数落盘前改用新的 `overseas_index.drop_unsettled(rows, code)`，
按该市场**自己的**收盘时刻判断，没收盘就把今天这行剔掉。A 股指数照旧走原来的逻辑，一行没动。

顺带修了两处相关的：

- **每日同步的时间键**：`_index_guard_loop()` 原来用北京日期做「今天同步过没有」的键。
  美股夜里开盘时北京已经是次日，导致收盘后那一轮反而不补 —— 改成用该市场的**结算日**做键。
- **判断漏了周末**：`settled_key()` 原来周六会返回周五以外的日期，周末那轮同步每次空转，已修。

### 四、新增接口 `GET /api/idx_live`

只推**此刻正在开盘**的海外市场快照，全休市就返回空数组：

```json
{"ok": true, "ts": "2026-11-28 22:35:07", "n": 2,
 "open": ["us.dji", "us.ixic"],
 "items": [{"code": "us.dji", "name": "道琼斯", "price": 51000.11,
            "pre": 50774.94, "pct": 0.44,
            "sess": {"state": "open", "state_cn": "盘中",
                     "tz": "America/New_York", "local": "2026-11-30 10:35"}}]}
```

前端 `idxlLiveTick()` 每 15 秒打一次，只覆盖 `last` / `pct` / `sess` 三个字段，
不重拉日 K、不重画整页。当前选中那只还会顺带刷一次分时。

### 五、实测

- `session()` / `is_settled()` / `drop_unsettled()` 用假时钟逐条验证：美股北京 20:00 `未开`、
  22:35 `盘中`、次日 05:30 `收盘`；恒生北京 12:30 `午休`；日经北京 09:30 `盘中`；
  A50 北京 23:00 `盘中`（夜盘）、05:30 `未开`；伦敦北京 17:00 `盘中`
- `is_settled('us.dji', '2026-11-30')` @北京 22:10 = **False**（修复点）、@北京次日 06:00 = **True**
- `drop_unsettled('jp.n225')` @北京 15:00 剔掉 `['2026-11-28', '2026-11-30']` ✔
- `GET /api/idx_list?limit=2`：31 行 / 0.52 秒，海外 14 行都带 `sess`
- 周六（全球休市）`GET /api/idx_live` → `n=0, open=[], items=[]` ✔
- 前端模拟「美股盘中」响应：`道指` 行变成 `道指 盘中 51000.11 +0.44%`，
  状态金字 + 4px 圆点，`#idxl-msg` 显示 `盘中刷新 22:35`，定时器保持运行 ✔
- 左列 244px 宽度下，`富时100` / `SENSEX` / `KOSPI` 名字不再被省略号截断（状态缩成两个字后留出的空间）

### 六、改动文件

| 文件 | 改了什么 |
|---|---|
| `quant_terminal/overseas_index.py` | 新增 `_SESS` 时段表、`session()` / `is_settled()` / `settled_key()` / `drop_unsettled()` / `snapshots()` |
| `quant_terminal/idx_store.py` | `_ensure_overseas` / `_sync_overseas` 改用 `drop_unsettled`；`list_view()` 每行加 `sess` 字段 |
| `quant_terminal/server.py` | 新增 `/api/idx_live`；`_index_guard_loop` 的同步键改用市场结算日 |
| `quant_terminal/terminal.html` | 左列状态标签 `idxlSessTag()`；盘中轮询 `idxlLiveStart/Stop/Tick()` |

## v2.409 — 2026-11-28

### 一、这次做了什么

「市场总览 → 指数一览」从 17 只扩到 **31 只**，新增 **14 个海外指数**，而且**历史全部存在本地**
（`kline_data/index_daily/` 下每个指数一个 CSV，跟 A 股指数同一套格式、同一个目录）。

| 代码 | 名称 | 短名 | 本地历史 |
|---|---|---|---|
| us.dji | 道琼斯 | 道指 | 5765 根 / 2004-01-02 ~ |
| us.ixic | 纳斯达克 | 纳指 | 5763 根 / 2004-01-02 ~ |
| us.ndx | 纳斯达克100 | 纳100 | 3214 根 / 2014-02-18 ~ |
| us.inx | 标普500 | 标普 | 5766 根 / 2004-01-02 ~ |
| hk.hsi | 恒生指数 | 恒生 | 1000 根 / 2022-11-03 ~ |
| jp.n225 | 日经225 | 日经 | 1000 根 / 2022-11-14 ~ |
| kr.ks11 | 韩国KOSPI | KOSPI | 1000 根 / 2022-11-03 ~ |
| tw.twii | 台湾加权 | 台湾 | 1000 根 / 2022-10-12 ~ |
| au.as51 | 澳大利亚标普200 | AS51 | 1000 根 / 2022-12-29 ~ |
| uk.ftse | 英国富时100 | 富时100 | 1000 根 / 2022-12-14 ~ |
| de.gdaxi | 德国DAX30 | DAX | 1000 根 / 2022-12-23 ~ |
| fr.fchi | 法国CAC40 | CAC40 | 1000 根 / 2022-12-30 ~ |
| in.sensex | 印度孟买SENSEX | SENSEX | 1000 根 / 2022-11-24 ~ |
| sg.cn00y | 富时中国A50期货 | A50 | 2594 根 / 2016-11-28 ~ |

### 二、四条日K源（为什么不是一个接口搞定）

不是我们挑三拣四，是实测下来每个源覆盖的范围不一样：

1. **美股四只 → 新浪美股日K JSONP**
   `stock.finance.sina.com.cn/usstock/api/jsonp.php/var%20_=/US_MinKService.getDailyK?symbol=.DJI`
   直连可用、**不需要 py_mini_racer**（akshare 那个 `index_us_stock_sina` 内部就是它 + JS 解密，
   慢且非线程安全，所以这里自己打原始接口）。能回溯到 2004 年。
2. **日经/韩国/台湾/欧洲/印度/澳洲 → 新浪全球指数日K**
   `gi.finance.sina.com.cn/hq/daily?symbol=NKY&num=1000`
   ⚠ 返回结构是 `{"code":0,"result":{"data":[...]}}`（**不是**顶层 `data`）；
   ⚠ `num` 上限**卡死在 1000 根**，翻页参数（page/start/offset）全部无效 ⇒ 这几只只能回溯约 4 年。
3. **恒生 → 腾讯 `hkHSI`**（新浪 gi 没有恒生；列序与 `_norm_tencent_bars` 完全一致，直接复用）；
4. **A50 期货 → 新浪期货 JSONP**
   `stock.finance.sina.com.cn/futures/api/jsonp.php/var%20_=/GlobalFuturesService.getGlobalFuturesDailyKLine?symbol=CHA50CFD`
   2594 根 / 2016-11-28 起。字段里没有成交额，只有 `volume` 和 `position`（持仓量）。

### 三、分时（实时走势）

**只有一条通路：东财 `push2his` 的 `stock/trends2/get`，而且必须走 http**（https 那条 `RemoteDisconnected`）。
13/14 只都有分时，各 211~751 个点。

🔴 **纳指100（us.ndx）没有分时可用** —— 这不是没做，是**数据源本身没有**：东财 `100.NDX` 那个 secid
返回的其实是「纳斯达克综合」（数值 24129.50 与新浪 `gb_$ixic` 一模一样），真正的纳指100 东财没有；
新浪/腾讯/Yahoo/同花顺各条路都试过（腾讯只回 1 个点、Yahoo 403、同花顺 404）。
所以界面上选到它会显示一行灰字「纳100 暂无分时数据源，可看日K」，**不是报错**。

### 四、几个必须知道的口径与坑

- **东财 `100.NDX` 就是纳斯达克综合**，所以 `us.ixic`（纳指）的分时借用了它；`us.ndx`（纳指100）反而没分时。
- **东财对期货只放大 10 倍，不是 100 倍**。A50 期货 `f43=130510` 对应 `13051.0` ⇒ 除 10。
  第一版按除 100 算出来是 `1305.1`，已修。
- **海外交易时段与 A 股不同**（美股 22:30 开盘、亚洲白天），所以 `_index_guard_loop` 对海外指数
  **跳过 `_is_trade_window()` 判断**，否则会被 A 股时段整天挡住永远不同步。
- **本轮不造海外 live bar**（`_live_index_bar` 对海外直接返回 None）。理由三条：
  ① 硬造一个没收盘的 bar 会在海外休市日写进假行；② `/api/idx_list` 的设计前提是「只读本地零网络」；
  ③ 指数一览只画历史日K + 分时，本来就不依赖 live。海外的实时价由 `overseas_index.snapshot()` 单独供。
- **`MarketSentiment.fetch()` 必须过滤海外码** —— `ds.fetch_realtime()` 只认 sina/tencent 的 A 股代码，
  海外码传进去会被当成个股拼出垃圾请求。现在先滤掉，再用 `snapshot()` 单独补实时价。

### 五、新增 / 改动的文件

- **新增 `quant_terminal/overseas_index.py`**（约 380 行）：14 个指数的唯一一份代码表（代码/名称/短名/
  源类型/源符号/东财 secid）+ `full_bars()` / `tail_bars()` / `minute()` / `snapshot()` / `selftest()`。
- `quant_terminal/idx_registry.py`：`ALL` 加 14 项（`src='overseas'`）、新增 `OVERSEAS_CODES` 常量、
  `LIST_CODES` 末尾追加、`selftest()` 的 src 白名单加 `'overseas'`。
- `quant_terminal/idx_store.py`：`IDX_INFO` 加 14 项显示名/短名、`LIST_CODES` 同步、新增 `_is_overseas()`、
  `_ensure_overseas()` / `_sync_overseas()` 两个 helper，`ensure` / `sync` / `deepen` 三处加分流。
- `quant_terminal/engine.py`：`_fetch_index_full` / `_fetch_index_tail` / `_live_index_bar` 三处加
  `src_of(code)=='overseas'` 分支；`MarketSentiment.fetch()` 过滤海外码 + 单独补实时价。
- `quant_terminal/server.py`：`mini_minute` 的 `kind=='index'` 加海外分支（否则会拼出 `szus.DJI` 炸掉）；
  `_index_guard_loop` 对海外跳过 A 股盘中判定；分时失败兜底把 `no_minute` 透出来（区分「没有源」和「取数失败」）。
- `quant_terminal/terminal.html`：`idxlLoadM` 加「暂无分时数据源」软提示分支（灰字，不是红字报错）；
  `idxlDrawM` 的分时线色改成按「末价 vs 昨收」红/绿 + 渐变面积（原来是恒定金色，看不出涨跌）。

### 六、实测

- `idx_store.selftest()`：31 只全部有本地历史，14 只海外全部就位。
- `GET /api/idx_list?limit=2` → **31 行**，海外 14 行都在，`regime` 也算出来了（30 行以上就能算）。
- `GET /api/kline?code=us.dji` → `count=5765, last_date=2026-11-27, is_index=true`。
- `GET /api/mini_minute?kind=index&code=us.dji` → `ok=true, source=东财分时, 211 点, pre=50182.95`。
- `GET /api/mini_minute?kind=index&code=us.ndx` → `ok=false, no_minute=纳100 暂无分时数据源，可看日K`。
- 浏览器实测（1707×979，深/浅主题各一张）：左列 31 行、海外 14 行短名/现价/涨跌幅/趋势词都正常；
  选道琼斯 → 日K 5765 根全画出来 + 分时 211 点红色渐变；选纳指100 → 日K 正常 + 分时灰字提示。

### 七、首次落盘耗时

14 只全量拉一遍 **4.3 秒**（美股四只各 0.4~0.6 秒，其余 0.2~0.3 秒）。
后续开机预热走 `idx_store.prewarm()` 自动跑，盘后 `_index_guard_loop` 每日增量（只拉最近 10 根比对末行）。

## v2.408 — 2026-11-28

窗口版 K 线：分时图的渐变改成按 0 轴分色（0 轴上方红、下方绿），不再整天一个颜色。

### 一、改的是什么

v2.404 照 TSP 做分时渐变时，颜色是按**收盘涨跌**定的：一只票收绿，整块面积就从上到下都是绿色 —— 哪怕上午一直在 0 轴上方。

用户 m10795 指出这不合理：**渐变应该跟着走势本身走**，落在 0 轴上方的那一段染红、落在下方的那一段染绿，跟收盘是涨是跌无关。

### 二、怎么做的

把「涨幅」这一条线拆成两条只画面积、不画线的辅助 series：

```js
var posPcts = [], negPcts = [];
for (var _j = 0; _j < pcts.length; _j++) {
  posPcts.push(pcts[_j] > 0 ? pcts[_j] : 0);   // 只保留 0 轴上方的部分
  negPcts.push(pcts[_j] < 0 ? pcts[_j] : 0);   // 只保留 0 轴下方的部分
}
```

两条各自带一个 `areaStyle`，关键是 `origin: 0` —— 面积从 **0 轴**长出来，而不是从 series 的最小值：

```js
// 上方：0 轴处最浓 (0.45)，向上到顶几乎透明 (0.03)
var areaUpStyle = {origin:0, color:{type:'linear', x:0, y:0, x2:0, y2:1,
  colorStops:[{offset:0, color:'rgba(199,64,64,0.45)'}, {offset:1, color:'rgba(199,64,64,0.03)'}]}};
// 下方：反过来，0 轴处最淡，向下到底最浓
var areaDnStyle = {origin:0, color:{type:'linear', x:0, y:0, x2:0, y2:1,
  colorStops:[{offset:0, color:'rgba(34,197,94,0.03)'}, {offset:1, color:'rgba(34,197,94,0.45)'}]}};
```

两条辅助 series 都设 `silent:true, tooltip:{show:false}, emphasis:{disabled:true}`，所以**鼠标浮窗里不会多出这两条**（实测浮窗仍然只有 量 / 涨幅 / 均价 三行）。

`lineStyle` 的线色仍按收盘涨跌（收绿就是绿线、收红就是红线），只有**面积填充**改成按 0 轴分段。

### 三、实测

- `_chk286.py` JS 语法检查：**script blocks = 24 / failed = 0**
- 浏览器 series 实测（000678 襄阳轴承）：`['_areab', '_areaa', '涨幅', '均价', '量']`，两条辅助各 267 个点
- **像素级取色**（canvas `getImageData`）：
  - 深色主题：0 轴上方 `[200,65,65,51]`（红）、下方 `[34,198,96,45]`（绿）
  - 浅色主题：同样是 0 轴上方红、下方绿，分界正好落在虚线 0 轴上
- 目视：000678 襄阳轴承（-6.06%，上午冲高后午后跳水）—— 0 轴上方一段红、下方三段绿，边界干净；603960 克来机电（+10.02%，全天几乎都在 0 轴上方）—— 整块红
- 浮窗不受影响：`11:30 / 量 1,573 / 涨幅 -0.41 / 均价 0.719`

### 四、改动文件

- `quant_terminal/terminal.html`：1,567,599 → 1,568,748 字节（`stkDrawMinute()` 里 series 从 3 条变 5 条，新增 `posPcts` / `negPcts` / `areaUpStyle` / `areaDnStyle`）

## v2.407 — 2026-11-28

### 问题

从 GitHub 下载的人，装好依赖以后**没有任何一键启动的办法**：

- 仓库里没有任何 `.lnk` / `.bat` 启动入口，只能照着 README 敲 `python -m quant_terminal.server`
- `quant_terminal/launcher.py` 其实早就写好并能用，但它只是 `.py`，新用户不知道要把它做成快捷方式
- `quant_terminal/watchdog_hidden.vbs` 里写死了作者本机的路径
  （`C:\Users\89302\...\python.exe` 和 `D:\AI Working\BS King\...`），
  别人 clone 下来一跑就失败，开机自启守护等于没有

### 改法

**1. 新增 `一键创建桌面图标.bat`（仓库根目录）**

双击一次即可，它会：

- 自动找 `py` / `python`（找不到就提示去 python.org 装、并提醒勾选 Add to PATH）
- 检查 `pip install -r requirements.txt` 有没有跑过（没跑就提示先跑）
- 在**桌面**和**开始菜单**各建一个「BS King 量化终端」图标
- 图标指向 `pythonw.exe`（无黑窗）+ `quant_terminal/launcher.py`，工作目录 = 仓库根

以后双击那个图标就是一键启动：起服务 → 等就绪 → 打开应用窗口。

**2. `quant_terminal/launcher.py`**

- 新增 `--make-shortcut`：建桌面 + 开始菜单快捷方式（用 PowerShell 的 `WScript.Shell` COM，
  不依赖任何第三方库）
- 新增 **Edge 兜底**：找不到 Chrome 就用 Edge，同样是 Chromium、同样支持 `--app=`，
  开出来一样是无地址栏的应用窗口（新增 `EDGE_PATHS` / `edge_exe()` / `app_browser()`）
- `--check` 体检多打印 `edge` / `app_browser` / `python` 三项
- 修掉一个 GBK 控制台崩溃：`✔/✘` 这两个字符在 cmd 里会 `UnicodeEncodeError`，
  文案改成 `[OK]` / `[失败]`，并对 stdout/stderr 加 `errors='replace'`

**3. `quant_terminal/watchdog_hidden.vbs` 重写成可移植版**

- 路径全部从 `WScript.ScriptFullName` 推算（`quant_terminal` 的父目录 = 仓库根），不再有绝对路径
- Python 按顺序找：`%LOCALAPPDATA%\Programs\Python\Python312/311/313\pythonw.exe` →
  `C:\Python3xx\pythonw.exe` → `where pythonw.exe` → `where python.exe`
- 文件改用 **UTF-16LE + BOM** 保存（Windows 脚本宿主对无 BOM 文件的编码判断不可靠，中文注释容易乱码）
- 一份代码在任何机器、任何目录都能跑

**4. `README.md` 启动方式 A 改写**

原来写的是「手动把 launcher.py 做成快捷方式（目标 pythonw.exe、参数 …、起始位置 …）」——
对普通用户太难。现在只有一句：**双击 `一键创建桌面图标.bat`**。

### 实测

- 在本机用 F: 仓库跑 `一键创建桌面图标.bat`：桌面 + 开始菜单两个图标都建成，
  属性核对 `Target=pythonw.exe`、`Arguments="<仓库>\quant_terminal\launcher.py"`、
  `WorkingDirectory=<仓库根>`、`WindowStyle=7`（最小化启动器自身，窗口由 Chrome `--app` 打开）
- 图标：自用版有 `_开发产物\文档\图标\BSKing8799.ico` 就用它，开源版没有会自动退回
  `quant_terminal/favicon.ico`（不报错、不影响使用）
- 端到端：先杀掉 8799 → 双击建出来的图标 → **4.8 秒**服务就绪并打开应用窗口
  （日志：`拉起服务器 … → 服务已就绪 (用时 1.7 秒) → 完成: started`）
- 服务已在跑时再双击 → 直接把已有窗口切到前台，不开第二个
- 新的 `watchdog_hidden.vbs`：用 `cscript` 跑通，能正确拉起
  `pythonw.exe watchdog.py`（不再需要任何写死的路径）

### 改动文件

- `一键创建桌面图标.bat`（新增）
- `quant_terminal/launcher.py`
- `quant_terminal/watchdog_hidden.vbs`（重写）
- `README.md`
- `VERSION`

## v2.406 — 2026-11-28

### 双击图标即启动并使用（用户 m10342）

**问题**：开始菜单/桌面的 `BS King量化看盘选股终端` 快捷方式其实只是一个 Chrome 应用快捷方式——
目标写的是 `chrome.exe --start-maximized --app=http://127.0.0.1:8799`，**从不碰本地服务**。
服务本来就只有 `启动终端.bat` / 后台 vbs / watchdog 那几条路会拉，快捷方式没走它们，
所以"点图标没反应/打不开"其实是"浏览器开了、服务没起"。

**改法**：新增 `quant_terminal/launcher.py`，把快捷方式指向它。

| 场景 | 行为 |
|---|---|
| 服务已在跑 + 窗口已开 | 把窗口切到前台，**不再开第二个窗口**（0.0 秒返回） |
| 服务已在跑 + 窗口没开 | 直接打开应用窗口 |
| 服务没跑 | 无窗口拉起 server → 轮询 `/api/status` 就绪 → 打开窗口（实测 4.6 秒） |
| 端口被占但无响应（上次崩了没退干净） | 判定残留进程 → `taskkill` 清掉 → 重起（实测 5.8 秒） |
| 起不来 | 弹窗说明 + 指向 `quant_terminal/launcher.log` |

**关键实现细节（踩过的坑都写进注释了）**：
- **探测必须绕开系统代理**：本机 SSR 常挂，`urllib` 默认会把 `http://127.0.0.1:8799` 也交给代理转发，
  代理一 hang 就恒判"服务器死了"（`watchdog.py` 里同一个坑）。用 `ProxyHandler({})` 强制直连。
- 拉起服务用 `pythonw.exe -m quant_terminal.server` + `CREATE_NO_WINDOW | DETACHED`，绝不闪黑窗。
- **只在探测失败时才清理端口**，服务健康时绝不动它（否则每次点击都重启服务）。
- 找"已在运行的窗口"要**排除自己**（启动动画标题也叫 BS King）且**过滤小于 300×200 的窗户**，
  否则会把 splash 或提示条当成应用窗口，出现"点图标没打开任何东西"的假象。

**新增启动参数**：
```bat
python launcher.py              :: 双击等价: 带动画 + 自动打开窗口
python launcher.py --check      :: 只体检(打印 JSON), 不启动不打开
python launcher.py --no-open    :: 只拉起服务, 不打开浏览器
python launcher.py --no-splash  :: 不显示启动动画
```

**同时修的**：
- 删掉历史遗留的 `quant_terminal/.watchdog_off`（2026-11-22 排查时落的，导致守护一直休眠）。
  实测恢复后：杀服务 → 10 秒内被 watchdog 自动拉回。
- 图标优先用 `_开发产物\文档\图标\BSKing8799.ico`，没有则退回仓库自带 `quant_terminal/favicon.ico`
  （开源版用户没有那个私有目录）。

**改动文件**：
- `quant_terminal/launcher.py`（新增，13,439 B）
- `README.md` "快速开始 / 3. 启动" 增补"双击图标"一节
- `VERSION` → v2.406

---

## v2.405 — 2026-11-28

### 修「拉到空数据」被当成「拉不到数据」（用户 m10129）

#### 一、问题

同花顺的**跌停池**在 2026-11-27 返回了正常的 HTTP 200，`pagination.total = 0` ——
那天全市场 5,382 只上涨、181 只下跌、涨跌幅中位数 **+6.91%**，是极端普涨日，
真实跌停只有 1 只（001219 青岛食品，收盘 17.39 正好压在跌停价 17.3880）。
上游给 0 条是「**今天确实没有**」，不是「接口坏了」。

但代码把这两种情况混成了一件：

1. `fuyao_limit._cached_pool()` 里 `if not val:` 只会往「回捞旧缓存」走，
   从来没记录过「这次是真的拉到 0 条，还是拉取本身就失败了」；
2. `ladder_scan.ladder()` 拿到空列表 ⇒ `allst` 为空 ⇒ 走 `else` 分支去读 lastgood 存档，
   并写死一句 `errors = ['本次拉取失败, 显示的是 … 的存档']`；
3. 前端 `ldrWhen()` 只看 `d.stale` 就输出橙字「⚠ 上游暂时不可用」。

结果：界面显示的是 11-26 那 7 只跌停 + 橙色警告，看着像接口故障，
其实当天**根本没有跌停**。这正是用户指出的缺陷。

#### 二、改法（三层都改，但不改任何函数的返回形状）

**`quant_terminal/fuyao_limit.py`**

- 新增模块级 `_FETCH`（最近一次真实拉取的结果）和 `_POOL_TOTAL`（上游 `pagination.total` 原值）
- `_pool()` 开头清空本次 `total`、每页拿到后写入 —— 拉取抛异常时不会误用上一次的 total
- `_cached_pool()` 三条出口都记账：
  - `except` 分支：`{'ok': False, 'confirmed_empty': False, …}`
  - 空结果分支：先算 `confirmed = (total is not None and int(total) == 0)`；
    **确认 0 条时直接返回空列表**（不再回捞旧缓存、不写「返回空」日志），
    并记 `confirmed_empty = True`
  - 正常分支：`{'ok': True, 'confirmed_empty': False, …}`
- 新增 `last_fetch(api, date)` 给调用方查询
- `limit_down_pool()` 把 `date` 提前定死：`build()` 里的 `_pool` 和 `_cached_pool` 的 key
  必须用同一个日期，否则 `date=None` 时前者查「今天」、后者 key 是「上一交易日」，total 对不上

**`quant_terminal/ladder_scan.py`**

- 新增 `_empty_ok`：从 `fuyao_limit.last_fetch()` 读 `confirmed_empty`
- 返回体加 `empty_confirmed` 字段（默认 `False`）
- 存档覆盖逻辑从 `if 有数据 / else 读存档` 改成三分支：
  `if 有数据 → 覆盖存档` ／ `elif confirmed_empty and not errors → 如实返回 0 条，不读存档、不标 stale`
  ／ `else → 拉取失败，回落存档 + stale=True`
- stale 分支显式写 `empty_confirmed = False`（存档 payload 里可能残留 `True`）

**`quant_terminal/terminal.html`**

- `ldrWhen()` 新增分支：`d.empty_confirmed` ⇒ `" · 11-28 05:01 已确认 0 条"`（灰色，不是橙色警告）
- `ldrLoad()` 成功分支：确认 0 条时显示 `"共 0 只 · 今日确认没有跌停 · 0.2s · … 已确认 0 条"`，颜色用默认灰
- `ldrRender()` 空表格文案：确认 0 条时 `"今日确认没有连跌 —— 上游已正常返回 0 条"`（`--tx2`），
  否则仍是 `"今日无连跌数据"`（`--tx3`）

#### 三、三种状态怎么区分

| 上游实际情况 | `last_fetch()` | `ladder()` 返回 | 界面 |
|---|---|---|---|
| 正常响应、明确 0 条 | `ok=True, confirmed_empty=True, total=0` | `total=0, empty_confirmed=True, stale=False, errors=[]` | 「共 0 只 · 今日确认没有跌停 · 已确认 0 条」灰字 |
| 正常响应、有 N 条 | `ok=True, confirmed_empty=False, total=N` | 正常数据 | 「共 N 只 · …」绿字 |
| 异常（5003 / 超时 / 无数据） | `ok=False, err='…'` | 回落 lastgood，`stale=True`，`errors` 带出原因 | 橙字「⚠ 上游暂时不可用, 显示 … 的存档」 |
| 返回空但 total≠0（抖动） | `ok=True, confirmed_empty=False, total=41` | 照旧回捞旧缓存 | 不变 |

#### 四、实测

- 单元测试 9 组 20 项断言全过（`_t405.py`）：确认 0 条 / 抖动 total=41 / 抛异常无缓存 /
  抛异常有旧缓存 / 正常 N 条 / `limit_down_pool(None)` 日期一致 / ladder 三分支 / 涨停方向不受影响
- 真实接口：`GET /api/ladder?direction=down` →
  `{"ok":true,"total":0,"stale":false,"empty_confirmed":true,"errors":[]}`（11-27 确认无跌停）
- 涨停方向不受影响：`total=500, counts={up:423,broken:41,failed:36}`
- 模拟上游全挂（monkeypatch `_fq._req` 抛 5003）→ 正确回落 11-26 的 7 只存档，
  `stale=True, empty_confirmed=False, errors=['…code=5003…','本次拉取失败, 显示的是 … 的存档']`
- 浏览器实测：跌停方向 `#ldr-msg` = `共 0 只 · 今日确认没有跌停 · 0.19s · 11-28 05:02 已确认 0 条`，
  颜色 `rgb(139,149,163)`（灰）而非橙；表格区 `今日确认没有连跌 —— 上游已正常返回 0 条`

#### 五、改动文件

`quant_terminal/fuyao_limit.py`、`quant_terminal/ladder_scan.py`、`quant_terminal/terminal.html`

## v2.404 — 2026-11-28

### 修「窗口版K线切股票串档」+ 照 TSP 重做窗口比例 / 分时渐变 / 信息区字号

用户 m09720（「有个BUG：涨幅榜，跌幅榜，成交额榜，活跃换手。这四个模块中的股票，点击后
打开的窗口版K线图顶栏有个左右切换股票的按钮，不管我打开的是哪一个模块的股票，切换下一个
都会跑到第一个模块「涨幅榜」的股票列表第一只开始往后切……窗口版K线图界面高度太高导致比例
看起来不对劲……分时图上涨有渐变红，下跌有渐变绿……现价、涨跌值、涨跌幅等等数据的文字
有大有小，你全部统一一个大小……你完全可以去参考 TSP 的 UI」）。

**一、串档 BUG（根因 + 修法）**

根因在 `mktPick(code, name)`：第三个参数写死成了 `mktSt.data.top_gainers`，
所以不管从哪张榜点进来，`stkSt.list` 永远是涨幅榜那 10 只，`‹ ›` 自然从涨幅榜第一只开始切。

- `MKT_LISTS(d)` 的 `list(title, rows, mode, lid)` 新增 `lid`（`gain`/`loss`/`amount`/`active`），
  每张榜渲染时把整份榜单存进 `window._mktPickLists[lid]`
- 行 `onclick` 从 `mktPick(code,name)` 改成 `mktPick(code,name,lid)`
- `mktPick(code, name, lid)`：传了 `lid` 且缓存里有 → 用那份列表打开窗口版 K 线
- **没传 `lid` 的入口（涨停梯队代表股 / 概念与行业热度领涨领跌 / 最高连板代表股）只给单只**，
  不再回落成「涨幅榜列表」—— 那正是用户感知到的「串档感」

**二、窗口比例（照 TSP）**

- TSP 弹窗是 `w-[96vw] max-w-[1360px] max-h-[95vh]`：**宽度封顶、高度由内容撑开**。
  我们原来是 `height = 95vh` 整屏拉满，两张图被拉得又扁又长。
- `stkLayout()`：`H = min(95vh, 700)`（放大模式仍是整屏）
- 左右比例照 TSP 的 `xl:grid-cols-[1.3fr_1fr]`：日K 左占 1.3 份、分时右占 1 份
  （实测 1360×700 的窗口里日K 767px / 分时 590px）
- 两栏各加一行标题：「日K」「分时走势」+ 当日读数（照 TSP 的 OHLC 摘要行）

**三、分时图渐变（照抄 TSP `EChartsIntraday.tsx`）**

线色和填充色都按「最新价 vs 昨收」定，不再是固定的青色：

| | 线色 | 渐变填充起点 |
|---|---|---|
| 上涨 | `#C74040` | `rgba(199,64,64,0.40)` |
| 下跌 | `#2D9B65` | `rgba(34,197,94,0.40)` |
| 平盘 | `#A1A1AA` | `rgba(180,180,190,0.40)` |

- 面积用线性渐变 `{type:'linear', x:0,y:0,x2:0,y2:1, colorStops:[{offset:0, 填充色}, {offset:1, 'rgba(0,0,0,0)'}]}`
- 量柱：涨 `rgba(240,68,56,0.6)` / 跌 `rgba(18,183,106,0.6)`
- 再加一条均价线（成交量加权累计均价），颜色照 TSP 用 `#F59E0B`
- 右侧挂一条价格轴（左轴是 %，右轴是价格），两轴步长严格对齐，读数不会叠字

**四、信息区字号统一**

- `stkInfoCell()` 原来标签 9px / 数值 11px，现统一 **12px**（TSP 容器就是 `text-[12px]`）
- 末尾的日期也 9px → 12px

**五、本次没动的**

- 日K 的涨跌停标注（板 / 连板数字 / 炸 / 停 / 撬、金色/紫色/绿色/淡黄色）保持 v2.403 的做法不变
- 顶栏结构（代码 / 名称 / ‹ n / N › / 半年·1年 / 放大 / 关闭）保持原样，
  只把分页符从 `1 · 10` 改成 TSP 风格的 `1 / 10`

**改动文件**：`quant_terminal/terminal.html`（纯前端，刷新页面即生效，不用重启服务）

## v2.403 — 2026-11-28

### 市场总览全面联动 + 窗口版 K 线改「日K / 分时」左右并列 + 涨跌停标注

用户 m09109（原文较长，四张截图对应四组改动）。

**一、市场总览的点击联动**

- 「涨停 / 跌停」整张卡 → 关闭市场总览、打开连板梯队窗（涨停方向）
- 「最高连板」的「6板」→ 同上
- 「6板」下方三个代表股 → 打开窗口版 K 线（与涨幅榜点个股同一套）
- 「涨停梯队」卡右上角「涨停 423 只」→ 打开连板梯队窗
- 概念 / 行业热度里的领涨、领跌股 → 打开窗口版 K 线（`stopPropagation` 阻止穿透到整行的板块点击）

新增 `mktGoLadder()`：先 `mktClose()` 再 `ldrOpen()`。
注意 `ldrSetDir()` 有 `if (LDR.direction === d) return;` 的早退，
所以要先判断方向，必要时先把 `LDR.direction` 置反再调，否则切不过去。

**二、涨停梯队卡**

- 「封板率 91%」的 `91%` 靠右（`margin-left:auto`，与卡片右边界对齐）
- 各阶梯下方代表股：原来是「≤3 只才显示」（导致 4 板、2 板没代表股），
  改成「有就显示，至多 5 只」
- 代表股字号 8px → 9px，颜色 `--tx3` → `--tx2`（提亮）
- 代表股可点击 → 窗口版 K 线
- 有首次封板时间的按时间早→晚排序

后端配合：`board_overview.py` 的 `_limit_block()` 给 `tiers[].stocks[]` 补了
`first_time` 字段（来自涨停池原始行的 `first_time`，形如 `09:25` / `13:10`），
排序键改为「有 first_time 的按时间升序在前，没有的按涨幅降序排后」。

**三、概念热度 / 行业热度**

- 领涨 / 领跌股简称后加 **北 / 创 / 科** 徽章（主板不加），复用 `mTagOf()` 与成交额榜同款样式
- 成分股「52只」颜色 `--tx3` → `--tx1`（提亮）
- 领涨股简称提亮 + 染红（`--up`），领跌股提亮 + 染绿（`--dn`）

**四、窗口版 K 线（大改）**

1. **日K 与分时左右并列**：`#stk-chart` 拆成 `#stk-kchart` / `#stk-mchart`，
   各占 50%，`stkLoad()` 改为并发拉 `/api/kline` 与 `/api/minute` 后各画各的。
   顶部原来的「日K / 分时」切换按钮隐藏（两个同时都在，不需要切了）。
2. **左上信息区**（新增 `stkPaintInfo()`）：
   现价、涨跌值、涨跌幅、市值、流通值、换手、开、高、低、收、实体涨跌幅、振幅、成交量 + 数据日期。
   - **换手用实际换手率口径** = 成交量(手) ÷ 自由流通股本(万股)，数据来自 `/api/mcap` 新增的 `free` 字段
     （由 `mcap.load_pair()` 一次扫描同时产出市值表与自由流通股本表）。
   - 实体涨跌幅 = (收 − 开) / 开，与 K 线实体一致。
3. **日K 涨跌停标注**（新增 `stkLimitMarks()`）：
   - 首板涨停标「**板**」、2 连板及以上标数字「**2**/**3**…」→ **金色**
   - 炸板（盘中触涨停、收盘没封住）标「**炸**」→ **紫色**
   - 跌停标「**停**」、连续跌停标数字（如「2」= 二连跌停）→ **绿色**
   - 撬板（盘中触跌停、收盘没封住）标「**撬**」→ **淡黄色**
   - 每日只出一个标注，优先级：跌停 > 涨停 > 炸板 > 撬板
   - 涨停价判据用「昨收 × (1 ± 幅度) 四舍五入到分」的真实价格，不用 9.8% 近似阈值
     （涨停池里有 9.77% 的票，用 9.8% 会漏）

**五、ST 幅度判定加数据自检（本轮实测中发现的问题）**

第一版按「名字含 ST / 退 → 5% 幅度」判定，结果 `600180 *ST瑞茂`
被判成 5%，K 线上硬生生冒出 **262 个**假「停」「撬」和连跌数字，
而该票最近 250 根实际最高 +11.15% / 最低 −10.98% —— 它是按 **10%** 在走的。

名字里的 ST 不可靠（摘帽 / 戴帽时点对不上、名字缓存过期都可能）。
现改为：名字带 ST 时**先看数据**，最近 250 根只要出现过 |涨跌幅| > 5.6% 的一天，
就按 10% 算，否则才按 5%。修完该票标注 262 → **65** 个，与真实走势逐日吻合
（11-16~11-23 连 6 个跌停，11-24 起反弹连板）。

**改动文件**

- `quant_terminal/board_overview.py` — tiers 补 first_time + 排序
- `quant_terminal/mcap.py` — `load_pair()` / `payload()` 加 `free`
- `quant_terminal/terminal.html` — 上述全部前端改动

**实测**

- `/api/board_overview`：6板 `克来机电 13:10`、4板 `*ST瑞茂 09:25 / 全筑股份 09:30 …`、3板 `证通电子 09:25 …`，按时间升序
- `/api/mcap`：`count 5586`、`free 5581` 条，`free[603960]=17114.03` 万股
- 603960 克来机电：信息区 `现价 22.51 / 涨幅 +10.02% / 换手 36.43% / 实体 +6.63% / 振幅 11.00%`，
  日K 标注 75 个，末尾 `11-20 板 → 11-23 2 → 11-24 3 → 11-25 4 → 11-26 5 → 11-27 6`，与 6 连板吻合
- 概念热度：`1 国家大基金持股 52只 · 燧原科技-U[科] +15.05%`（52只提亮、简称红色、科紫徽章）
- 深浅主题均实测通过

---

## v2.402 — 2026-11-28

### 「新高/新低」格改用用户指定的口径：高 / 收

用户 m09041：「这里还有个新高新低比的口径不对，从现在的数据来说这里应该显示 69/8 这个口径的对比」

**改了什么**

「盘中观察」区那一格 `新高/新低`，原来显示 `69/586`（最高价新高 / 最低价新低）。
现按用户指定改为 `69/8`：

- 分子 = **最高价口径** 的 60 日新高（今日 high ≥ 前 60 根最高价）
- 分母 = **收盘价口径** 的 60 日新低（今日 close ≤ 前 60 根最低价）

两个数与上面两张卡里的「38收/69高」中的 69、「8收/586低」中的 8 一一对应，
鼠标悬停该格会显示完整说明。

**注意：这一格是两把尺子混用**（分子用高价门槛、分母用收盘价门槛），
所以它和同一张卡上的「高低比 83%」不是同一套口径 —— 高低比按用户 m08806
的定案仍为 收盘价 / 收盘价（38/(38+8)=82.6%）。这是用户明确指定的，不是 bug。

**顺带**

`cell()` 增加了可选第 4 参 `tip`（悬停提示），不传时行为与原来完全一致。

**改动文件**

- `quant_terminal/terminal.html`（`MKT_TREND()` 的 `新高/新低` 格 + `cell()` 签名）

---

## v2.401 — 2026-11-28

### 60 日新高/新低：两个口径统一锚点（收 必是 高 的子集）

用户 m08995：「用于对比的今日之前的那个锚点，新高采用最高价，新低采用最低价，统一这个口径」

**为什么要改**

v2.400 里「收」用的锚点是「前 60 根最高收盘价」，而「高」用的是「前
60 根最高价」——两个锚点不是同一个数。前 60 根最高收盘通常比最高价低
约 2%（5,586 只里中位数 −2.00%，只有 3.0% 相等），所以「收」既有更低的
门槛、又拿更低的价去比，两个方向相反，导致 **收 73 > 高 69** 这种反直觉
结果。用户指出「最高价新高必然包含收盘价新高，应该只多不少」。

**改法**

锚点统一为「前 60 根，不含今天」：

- 新高锚点 `ph` = 前 60 根里最高的那根 **最高价**
- 新低锚点 `pl` = 前 60 根里最低的那根 **最低价**
- ① 高/低口径：`今日 high >= ph` / `今日 low <= pl`
- ② 收/收口径：`今日 close >= ph` / `今日 close <= pl`

因为「今收 ≤ 今高」，所以 ② 天然是 ① 的子集，只多不少成立。
高低比继续用收盘价口径（分子分母同时变）。

**实测（2026-11-27，5,591 只）**

| | 高/低口径 | 收/收口径 |
|---|---|---|
| 60日新高 | 69 | **38** |
| 60日新低 | 586 | **8** |
| 高低比 | — | **82.6%**（38/(38+8)） |

子集关系已实测校验：收 38 ≤ 高 69、收 8 ≤ 低 586，均成立。

**改动文件**

- `quant_terminal/board_overview.py`（`_facts_one()` 锚点统一，字段名不变）

---

## v2.400 — 2026-11-28

### 60 日新高/新低：两种口径同时显示

用户 m08806：「我们在8799中两种口径的数据都做出来，60日新高下方显示为：n收/n高
60日新低下面显示为：n收/n低。n为数量，收高低这些汉字的高度和大小为数字高度和
大小的一半。高低比的值都采用收盘价口径的数量来去比值。」

**改法**

- `board_overview.py`：`_facts_one()` 在原有「最高/最低价口径」之外，同时算一遍
  「收盘价口径」——今日 `close` ≥ 前 60 根最高收盘 / ≤ 前 60 根最低收盘。
  新增两个字段 `hi_cls` / `lo_cls`，`trend` 里输出 `new_high_close` / `new_low_close`。
- `terminal.html` 的 `MKT_TREND()`：两个格子改成 `n收/n高(低)` 的形式，
  数字 15px、汉字 7.5px（正好一半），斜杠 11px 用 `--tx3`。
- **高低比改用收盘价口径**：`hiC/(hiC+loC)`，不再用最高/最低价口径。
- 后端字段缺失时（例如旧存档）自动退回原来的单值显示，不会显示成 0。

**实测（2026-11-27，5,591 只）**

| 口径 | 60日新高 | 60日新低 |
|---|---|---|
| 最高/最低价（原） | 69 | 586 |
| 收盘价（TSP 同口径） | 73 | 16 |
| 高低比 | — | 82%（= 73/(73+16)） |

**改动文件**

- `quant_terminal/board_overview.py`
- `quant_terminal/terminal.html`

---

## v2.399 — 2026-11-27

### 连板梯队 / 龙虎榜 改成本地覆盖式单文件存档

**背景**：同花顺 fuyao 上游的「涨跌停池 + 龙虎榜」这一组数据源（内部代号 `hotspot_focus`）
从 2026-11-27 19:10:30 起整块故障，一直返回 `code=5003 数据源不可用`。
同 Key 同时刻的行情快照、热榜、交易日历都正常 ⇒ 不是我们的代码 / Key / 网络 / 参数问题。
但界面上直接变成「今日无连板数据」「龙虎榜不可用」，看着像"今天真没有"。

**做法**（对应用户 m08249 的四条要求）：

1. **每个数据集只有一个文件** —— 新增 `quant_terminal/lastgood.py`，
   存档固定落在 `data_archive/lastgood/<name>.json`，**文件名里不带日期、原地覆盖**，
   绝不按天累积。目前 5 个固定文件：
   `ladder_up` / `ladder_down` / `lhb_all` / `lhb_org` / `lhb_hm`。
2. **拿到新数据就覆盖**，且只有"更好的数据"才能覆盖：
   - 空表不覆盖（`count`/`total` 为 0 直接跳过）
   - 更旧的数据日不覆盖更新的（防上游回退到上一交易日把新数据盖成旧的）
   - 内容哈希没变跳过（免得每 30 秒重写一次盘）
3. **拉不到新数据就用旧数据** —— 两处兜底：
   - `fuyao_limit._cached_pool()` 的 `builder()` 包 try/except，异常时回捞本交易日的磁盘缓存
     （以前这里直接向上抛，一挂就整块空）
   - `ladder_scan.ladder()` / `fuyao_lhb.lhb_list()` 一条都没拿到时，读 lastgood 存档顶上，
     返回体标 `stale=true`，结构不变、前端不用改渲染
4. **界面显示数据时间** —— `#ldr-msg` / `#lh2-met` 多两段：
   - 正常：`· 数据 11-27 15:41`
   - 用存档顶上：`· ⚠ 上游暂时不可用, 显示 11-27 15:23 的存档 (2026-11-26 的行情, 7小时前)`（橙色）

**「数据时间」的口径**：取数据**实际采集时刻**，不是接口返回时刻。
`fuyao_limit` 每次返回都会记下 `_SRC[api:date] = {ts, cached}`
（磁盘缓存命中时 `ts` = 缓存文件 mtime），`ladder_scan` 只取**当日**那几路池子的最旧值。
这样上游挂掉回落缓存时，界面显示的是"这份数据本来是什么时候抓的"，
而不是假装成刚刚拉的实时数据。`fuyao_lhb` 同样处理（`cached` 为真时界面补一句「(本地缓存)」）。

**顺手清理磁盘**：`fuyao_limit.prune_cache(keep=40)` —— 按日期分文件的那批缓存
（`pool_*_YYYYMMDD.json` / `lhb_*_YYYYMMDD.json`）每类只保留最近 40 个交易日，
一小时最多跑一次，在 `limit_up_pool()` 末尾顺手触发。
实测：159 个文件时按 keep=8 试跑删掉 81 个、按生产默认 keep=40 一个都不删（最大分组 29 个）。

### 空结果不再覆盖窗口存档

`server.py` 的 `/api/ladder` 与 `/api/lhb` 往 `data_archive/window/` 写「打开窗口先秒显」的存档时，
加了闸：**总数为 0 或者是用旧存档顶上的结果，一律不写**。
以前一次上游故障就会把好好的 `ladder_up.json` 覆盖成 `total=0` 的空档，前端秒显也就跟着空了。

### 实测（同花顺仍在 5003 的状态下）

| 接口 | 结果 |
|---|---|
| `/api/ladder?direction=up` | 499 只（涨停 422 / 炸板 41 / 断板 36），`data_time=11-27 15:41`、`cached=true` |
| `/api/ladder?direction=down` | 7 只，`stale=true`、`data_date=2026-11-26` |
| `/api/lhb?board=all` | 73 只，`stale=true`、`data_time=11-27 15:23` |
| `/api/lhb?board=org` | 42 只 |
| `/api/lhb?board=hot_money` | 20 个游资分组 |

`data_archive/lastgood/` 连跑多次仍是 **5 个文件 / 约 245 KB**，确认不会无限变多。

### 改动文件

- 新增 `quant_terminal/lastgood.py`
- `quant_terminal/fuyao_limit.py`（异常兜底 + `prune_cache` + `last_src`）
- `quant_terminal/fuyao_lhb.py`（`_lhb_stale` 存档兜底 + `_SRC` 采集时刻）
- `quant_terminal/ladder_scan.py`（存档兜底 + `data_time` 取真实采集时刻）
- `quant_terminal/server.py`（空结果不覆盖窗口存档）
- `quant_terminal/terminal.html`（`ldrWhen` / `lh2When` / `ldrAgo` / `ldrSetMsg` 橙色档 / `lh2Met` 着色）

---

## v2.398 — 2026-11-27

### 去掉竞价打板「现价 > 20 元」的 ⚠ 警示（用户 m08007）

**背景**：现价列原本对「现价 > 20 元」的票标红加粗并加一个 `⚠`，
浮窗写着「v2.254 起放宽到 50 元不淘汰, 但价格偏高打板空间小, 请自行斟酌」。

**问题**：20 元这条线早就不是门槛了 —— 真正的硬门槛是 `PRICE_MAX = 50`（`auction_scan.py:114`），
`PRICE_SOFT = 20` 只是个「提醒」，而今天 39 只结果里有 7 只（鹿山新材 23.96 / 阿科力 23.75 /
三佳科技 22.07 / 拓山重工 43.08 / 快克智能 34.05 / 四川黄金 34.36 / 克来机电 22.51）都被标红，
既不影响任何判定，又让读者以为这些票有问题。

**改法**：纯前端，`quant_terminal/terminal.html` 两处。

- `terminal.html:10459` 删掉 `p20` / `p20Col` / `p20Tip` 三个变量，注释改成历史说明
- `terminal.html:10489` 渲染格改成统一 `color:var(--tx2)`，不再拼 `⚠`、不再有 `title`

```js
// 改前
+'<td style="'+p20Col+'"'+p20Tip+'>'+fmt(r.price,2)+(p20?' ⚠':'')+'</td>'
// 改后
+'<td style="color:var(--tx2)">'+fmt(r.price,2)+'</td>'
```

**故意没动后端**：`auction_scan.py` 仍照常返回 `price_over20` 字段（三处），
它不参与任何淘汰判定，留着保持接口兼容、也免去重启 8799。

**验证**：`_chk286.py` script blocks 24 / failed 0；浏览器实测 39 只票里 7 只超 20 元的
现价全部是 `rgb(142,142,150)` / `font-weight:400` / 无 `title` / 无 `⚠`；
「一字板参考」块本来就没这个标记，未受影响。

**改动文件**：`quant_terminal/terminal.html`、`VERSION`、`CHANGELOG.md`

---

## v2.397 — 2026-11-27

### 竞价打板正式扫描从 09:27:20 提前到 09:25:30（用户 m07732）

**起因**：竞价在 09:25:01 撮合定死，09:27 那条任务只是为了保险留的余量。
用「静默探针」在 09:25:30 与 09:27:20 各跑一遍同一条链路，逐字段对比后确认
**两个时点的数据完全等价**，于是把正式时点前移，给后续流程多留 2 分钟。

**对比结论**（2026-11-27 实盘，3 线档）：

| 维度 | 结果 |
|---|---|
| 入选票 | 39 只，**一只不多一只不少，顺序逐位相同** |
| 顶层 11 项 | 全部一致（日期 / 数据来源 snapshot / 模式 live / 上证竞价 0.1582 / 半仓 / 可买入 / 可执行 2 只 / 观察 20 只 / 备注全文 / 候选池 39） |
| 决策字段 | `verdict` `reason` `auct_pct` `vol_ratio` `auct_ratio` `price` `seal_rate` `prev_amt` × 39 只 = **312 格全一致** |
| 主推 / 备选 | 000993 闽东电力（5.05% / 10.89 / 量比 23.42）、003040 楚天龙（5.24% / 6.08 / 13.3） |

**唯一差异**：600467 好当家的流通市值，09:25:30 那趟算 57.9 亿、09:27 那趟算 59.2 亿。
原因是 `SH600467.csv` 的 mtime 正好是 **09:26:05** —— 9:26 的自动快照任务给这只票补了一根
11-26 的 K 线（收盘价 3.60→3.96、流通市值列从空变 59.2），而市值是按
`shares = 流通市值 / 最后收盘价` 反推的，基准变了。
两者都远低于 160 亿上限、`cap_near` 都是 False、`verdict` 都是 `watch` ⇒ **不影响任何结论**。
这类差异与「9:25 还是 9:27 拉竞价」无关，任何时刻只要有快照任务插在中间都会出现。

**改动**（`quant_terminal/auto_task.py`，13 处）：

| # | 位置 | 改动 |
|---|---|---|
| 1 | `TRADING_STATES` | 键 `927` → `925` |
| 2 | `SLOTS` | `(927, 20, 'auction', '竞价打板 (09:27:20 整)')` → `(925, 30, 'auction', '竞价打板 (09:25:30 整)')` |
| 3 | `_auction_late_window()` | 补跑窗 `09:28:00~09:28:59` → **`09:26:00~09:26:59`** |
| 4 | `_tick()` 迟到分支 | `hhmm = 927` → `hhmm = 925` |
| 5 | `_tick()` 通达信闸 | `hhmm != 927` → `hhmm != 925`（竞价不受通达信开关影响，这道豁免要跟着走） |
| 6 | `_tick()` 循环表 | `(927, 'auction', ...)` → `(925, ...)` |
| 7 | `_tick()` 补跑气泡 | `竞价打板 (09:28 补跑)` → `竞价打板 (09:26 补跑)` |
| 8 | `_loop()` 启动日志 | 时点文案同步 |
| 9 | `status()` | `(927, 'auction', ...)` → `(925, ...)`（前端/接口看到的时点） |
| 10~13 | 各处 docstring / 注释 | 同步到 09:25:30（含「到 09:30 还有 270 秒」） |

**09:27 那条确认不会再启动**：`_slot_now()` 按 `hhmm` 匹配 SLOTS，`927` 已不在表里；
`_slot_sec(927)` 返回 `None`；`_auction_late_window()` 上界改成 `92700`（不含）⇒
09:27:00 之后不会再有竞价补跑。单测覆盖了 09:27:20 / 09:28:00 两个时刻，均不触发。

**落盘时间不用改**：归档文件名与 `scan_time` 全部取真实时钟 ——
`archive.py` `_scan_path()` 的 `time.strftime('%Y%m%d-%H%M%S', time.localtime())`、
`server.py` 的 `datetime.now().strftime('%m-%d %H:%M:%S')`、`archive.py` 的 `'saved_ts': time.time()`，
没有任何硬编码时刻。扫描提前后，归档自动变成 `auction_<日期>_<日期>-0925xx_autoN.json`。

**单测**（假时钟 + 假线程 + mock runners，未触发真实扫描）：
09:25:29 不触发 / **09:25:30 触发** / 09:25:45 不重复 / 09:26:10 补跑触发（气泡名带「09:26 补跑」）/
09:26:40 不重复 / **09:27:20 不触发** / **09:28:00 不触发** / 09:24:59 不触发 / 09:30:00 不触发 /
补跑只给一次 / 周末不跑 / 页面心跳超时不跑 —— 全部通过。

**顺带撤除**：v2.396 临时加的「09:25:30 静默探针」整块守护线程（`_auction_probe_loop`）已删除，
`server.py` 里不再有任何探针调用点。`quant_terminal/auction_probe.py` 文件保留（无调用点，
不随发版下发），留作以后再做同类 A/B 对比时的现成工具。

**其它**：`terminal.html` 里 5 处「9:27 选股」文案改成「9:25 竞价选股」；`server.py` 顶部时点注释同步。

## v2.395 — 2026-11-26

### 修「一字板参考」的涨跌幅锁死在涨停价不更新（用户 m07131）

**症状**：竞价打板模式上方「📌 一字板参考」那块列表，`涨幅` / `现价` 两列永远停在 9:27 扫描那一刻的涨停价，
哪怕这只票当天早就炸板、甚至翻绿了，界面上还是 `10.01% / 30.10`。点行刷实时价只刷下方主表，参考块一动不动。

**根因两层（缺一不可）**：

| 层 | 位置 | 问题 |
|---|---|---|
| 前端 | `terminal.html` `refreshPrices()` | 收集待刷代码时只有 `scanResults` / `maMembers`，**`window._aurRefs`（参考名单）压根没被收集** ⇒ 这些票的实时价从来没请求过 |
| 后端 | `server.py` `_patch_scan_slot()` | 回写落盘时 `_buckets` 只装 `slot['results']`（和 wave 的 `wave_combos`），**`slot['auction_refs']` 不在里面** ⇒ 就算前端改了内存，切模式再切回来会被磁盘旧值盖回去 |

**改法**（两端各一处）：

1. 前端 `refreshPrices()`：
   - 收集代码时把 `window._aurRefs` 的 code 一起 push
   - 价格回来后单独一趟把 `_aurRefs[i].price / change_pct` 更新（参考票若同时也在主列表里，那是两个独立对象，必须各自更新）
   - 计数用 `_was` 去重，避免「已刷新 15 只 · 回写 29 只」这种自相矛盾
2. 后端 `_patch_scan_slot()`：
   - `_buckets` 里补 `slot['auction_refs']`
   - `hit` 改成按代码去重（`_hitc` 集合），同一只票在两个桶里只算一次

**验证**（2026-11-26 实盘 3 线档 15 只参考票）：

- 刷价前 4 只已炸板：西部材料 27.86→27.18（9.99%→7.3%）、特一药业 9.19→8.64（10.06%→3.47%）、
  东尼电子 30.10→25.79（10.01%→**-5.74%**）、上海沪工 14.34→13.35（9.97%→2.38%）
- 另 11 只仍在涨停，价格不变
- 内存 / DOM / 磁盘 `scan_cache.json` 三处一致
- 切到别的模式再切回竞价打板，参考块保持新值（不再退回 9:27 的旧值）
- `POST /api/scan/cache/prices` 返回 `{"patched": 15}`（去重后正好 = 参考票数）
- 主表 `results` 41 行不受影响

**说明**：`data_archive/scan/` 里的归档**一个字节未动**（归档是历史事实，不回写）；
`slot['auction_refs']` 的 `scan_time` 仍是 09:27:32，只有 `px_time` 更新到刷价时刻 —— 与主表口径一致。

## v2.393 — 2026-11-26

### 修的问题（用户 m06751 实测反馈）

v2.392 用「前一日阴线 + 5 日均量比 ≥ 1.2」判弱转强，11-26 收盘后发现**多染了两只**：

| 代码 | 简称 | 昨日量 ÷ 前日量 | 昨日量 ÷ 前5日均量 | 当日 |
|---|---|---|---|---|
| 002350 | 北京科锐 | **0.95 倍** | 1.27 | −0.90% |
| 002173 | 创新医疗 | **0.80 倍** | 1.29 | +2.14% |
| 002199 | 东晶电子 | 1.49 倍 | 2.62 | +10.04% |
| 002086 | 东方海洋 | 1.30 倍 | 1.59 | +9.91% |

根因：**只跟前面 5 日均量比，会把「下降通道里一天比一天缩量」的阴线也算成放量**。
北京科锐、创新医疗的量虽然比前 5 日均量高一点，但比前一天自己的量还小 —— 那是缩量，
不是放量。用户原话：「这两个票昨天的阴线连前天的量都没超过，怎么能算放量呢？」

### 改法

**后端** `quant_terminal/auction_scan.py`：`evaluate_one()` 新增两个字段

- `prev_up_vol` = 昨日成交量 > 前一日成交量（布尔，`hist[-1]['vol'] > hist[-2]['vol']`）
- `prev_vr1` = 昨日量 ÷ 前日量（倍数，浮窗里给人看）

**前端** `quant_terminal/terminal.html`：`aucW2S()` 增加 `if(!r.prev_up_vol) return null;`

弱转强完整判据变成三条同时满足：
1. 前一日是阴线（收 < 开）
2. 5 日量比 ≥ 1.2（`AUC_W2S_VR`）
3. **昨日量 > 前日量**（v2.393 新增）

浮窗文案同步加上「且是前一日的 X 倍」。

### 这个条件到底有没有用（5,591 只票全市场检验）

**数据集 A：竞价打板 10 份归档 284 行（口径：决策日收盘 vs 前收）**

| 条件 | n | 均涨 | 中位 | 胜率 | 涨停率 |
|---|---|---|---|---|---|
| 全部阴线 | 58 | +3.62% | +3.89% | 67% | 33% |
| 阴线 & VR5≥1.2 | 17 | +4.82% | +8.24% | 71% | 47% |
| **+ 量超前日** | **13** | **+6.16%** | **+9.91%** | **77%** | **54%** |
| + 量未超前日 | 4 | +0.48% | +0.62% | 50% | 25% |
| 阴线 & 量超前日（不加 VR） | 23 | +5.53% | +8.24% | 78% | 43% |
| 阴线 & 量未超前日（不加 VR） | 35 | +2.36% | +2.14% | 60% | 26% |
| 非阴线基准 | 226 | +4.29% | +5.15% | 70% | 40% |

⇒ **在本策略自己的样本里，加上这个条件后期望从 +4.82% 提到 +6.16%、胜率 71%→77%；
被剔除的那 4 只（含今天的北京科锐、创新医疗）平均只有 +0.48%。**

**数据集 B：全市场 5,591 只票、近 900 根 K 线（2023 起）**

筛选「阴线且跌 −3%~−9.5%（非跌停）+ VR5≥1.2 + 次日红开 1%~5%」：

| 分组 | n | 均涨（开盘买入→收盘） | 中位 | 胜率 |
|---|---|---|---|---|
| 全部 | 19,224 | +0.52% | +0.40% | 55% |
| 量超前日 | 14,594 | +0.54% | +0.52% | 57% |
| 量未超前日 | 4,630 | +0.44% | −0.17% | 47% |
| **剔除极端日后 全部** | **7,466** | **−0.25%** | **−0.73%** | **40%** |
| 剔除极端日后 量超前日 | 4,946 | −0.41% | −0.80% | 39% |
| 剔除极端日后 量未超前日 | 2,520 | +0.06% | −0.65% | 42% |

（极端日 = 同日命中 ≥ 50 只的 53 个交易日，多为千股跌停后的普涨反弹）

⇒ **大样本上这个条件的优势很弱**：不剔极端日是 +0.54% vs +0.44%（略好），
剔掉极端日两组都接近 0 甚至为负，方向还翻了。**说明它主要是在本策略样本里有效，
不是全市场普适规律 —— 但方向上「量要超前日」比「量比前 5 日均量」更贴近真实放量，
本策略样本 n=13 vs n=4 的差异是实打实的。**

### 改动文件

- `quant_terminal/auction_scan.py`：`evaluate_one()` 新增 `prev_up_vol` / `prev_vr1`
- `quant_terminal/terminal.html`：`aucW2S()` 加条件、`aucRainbowWhy()` 浮窗文案加「且是前一日的 X 倍」
- `VERSION` / `CHANGELOG.md`

### 存量数据

- `quant_terminal/scan_cache.json` 的两个竞价槽（3 线档 41 只、4 线档 22 只）已回填新字段，
  **3 线档弱转强命中从 4 只收敛到 2 只（东方海洋 1.30 倍 / 东晶电子 1.49 倍）**
- `data_archive/scan/` 一个字节未动

---

## v2.392 — 2026-11-26

### 竞价打板：弱转强（前一日放量阴线）简称染彩虹

**需求**（用户 m06467 第 1、3 条）
1. 弱转强阈值定在 **量比 1.2**
2. **彩虹优先于趋势色** —— 同一只票既命中弱转强、又命中行业/概念趋势色时，染彩虹（表头本来就能看到行业/概念，不必再靠染色提示）

**口径**
- 「前一日放量阴线」= 昨日 **收 < 开**（阴线；平盘算阳）**且** 昨日量 ÷ 昨日之前 5 日均量 **≥ 1.2**
- 不再单独判「今日竞价红开」：竞价打板模式选出来的票本来就全是高开（284 行历史归档 `auct_pct` 全部 > 0，最小 1.01%），这个条件恒成立
- 量比分母用的是 **yday 之前**那 5 根，与「竞价量比」（含 yday 的最近 5 根）分开——后者判当日竞价量，前者判昨日那根 K 线自己放没放量

**改法**

后端 `quant_terminal/auction_scan.py`（+1,015 字符）
1. 新增 `_prev5_vol_before(kline_rows, n=5)`：取 `kline_rows[-(n+1):-1]`，即 yday 之前 n 根均量
2. `evaluate_one()` 里算 `_pv5 = _prev5_vol_before(hist)`（紧跟 `turnover_t` 之后）
3. 行字典新增 3 个字段：
   - `prev_yin` = `yday.close < yday.open`
   - `prev_vr5` = `round(yday.vol / _pv5, 2)`（分母 ≤ 0 时给 `None`）
   - `prev_date` = `yday.date`

前端 `quant_terminal/terminal.html`（+1,261 字符）
1. 新增 `AUC_W2S_VR = 1.2` + `aucW2S(r)`（返回 `{vr, date}` 或 `null`）
2. `aucRainbowWhy(r)` 从「永远返回空串」改成真正实现，返回两行浮窗说明
3. `aucNameStyle(r)` 开头加 `if(aucRainbowWhy(r)) return '';` ⇒ **彩虹优先，命中弱转强就不再叠趋势色**
4. 简称格恢复 `class="rainbow"`，并在「昨日是阴线」时挂 `data-bs-tip` 说明量比与是否达标（未达标的也显示，方便自查为什么没染）

**验证**
- 函数级：用真实 11-26 日 K 喂 `evaluate_one()` —— `002199 东晶电子 prev_vr5=2.62`、`002086 东方海洋 1.59`、`002173 创新医疗 1.29`，与独立统计脚本算出的完全一致
- 前端实测（41 只 + 22 只两个档位的缓存槽）：`aucW2S` 命中 **4 只** = 东晶电子 2.62 / 东方海洋 1.59 / 创新医疗 1.29 / 北京科锐 1.27；DOM 上 `class="rainbow"` 2 只因前 30 行可见性
- 彩虹渲染实测：`background-image: linear-gradient(90deg, rgb(255,59,59), rgb(255,149,0), ...)` + `-webkit-text-fill-color: transparent`（静态彩虹，无动画）
- 趋势色仍生效：好当家（行业水产养殖 偏多 pct=33）→ `color:var(--lyellow)`；深色 `rgb(240,220,144)` / 浅色 `rgb(138,109,16)`
- 其它模式（`20`/`rebound`/`dipbuy`）`styled=0 / rainbow=0`，零污染
- JS 检查 `_chk286.py` → 24 blocks / 0 failed；`py_compile` OK

**存量缓存槽**：`quant_terminal/scan_cache.json` 的两个竞价槽（3 线档 41 只 / 4 线档 22 只）已按同一口径补算 `prev_yin/prev_vr5/prev_date`（重写整份，格式与服务端一致），**不重扫、`data_archive/scan/` 一字节未动**。下次扫描会自动带这三字段。

**关于「放量跌停」的统计结论**（用户 m06467 第 2 条，同批答复）
全市场 5,591 只票近 3 年「前一日跌停且阴线」17,468 次，其中次日红开 3,490 次：
- 红开 & 量比≥1.2：全样本 n=2,281 买开均 +1.21%、胜率 64%
- **但剔除 4 个千股跌停极端反弹日（2024-04-16 / 2024-10-09 / 2025-04-07 / 2026-03-23）后只剩 +0.20%、胜率 52%** ⇒ 长期看是零期望，不是稳定正期望
- 真正有区分度的是量比 **1.5~3 倍这一档**（+1.44~1.46%、胜率 65~70%），**≥5 倍反而最差**（+0.47%、胜率 47%，极端放量多是恐慌盘）
- 次日红开幅度越大、当天开盘买入越吃亏：红开 6~9% 时开→收 −1.03%、胜率仅 26%
- 东晶电子（2.62）与东方海洋（1.59）都落在最好的「1.5~3 倍」区间

**改动文件**：`quant_terminal/auction_scan.py` / `quant_terminal/terminal.html` / `VERSION` / `CHANGELOG.md`

## v2.391 — 2026-11-26

### 竞价打板：股票简称按所属行业/概念趋势色染色（原来的「彩虹」改为预留）

**需求**（用户 m06098）：竞价打板列表里的股票简称，按所属**行业或概念板块**的趋势颜色染色，
取两者里**最高的颜色级别**；非偏多及以上保持白色；**中性也要跟趋势色**。
原来「所属板块有偏多就整串彩虹」的逻辑保留，但要改成「前一日放量阴线 + 今日竞价高开」才染（弱转强口径，本轮只勘察）。

**改法**（3 处，`quant_terminal/terminal.html`）

1. 新增 `AUC_TIER` / `aucBestTrend(r)` / `aucNameStyle(r)` 三个函数，替换原 `aucRainbowWhy` 的染色判定：
   - `aucBestTrend(r)` 先取 `r.sector_status`/`r.sector_pct`（行业），再遍历 `r.concept_status` 全部概念，
     按 `强多头 > 偏多 > 中性 > 偏空` 取最高级别；**同级比 pct**（大的胜）
   - `aucNameStyle(r)` 返回 `color:...;font-weight:700`；**偏空及以下返回空串（保持默认白）**
2. 调用点 `var _arbT=aucRainbowWhy(r);` → `var _arbS=aucNameStyle(r);`
3. 简称格 `class="rainbow"` → `style="'+_arbS+'"`

**颜色口径**（复用现有 `ratingColor(st, pct)`，不新增颜色）

| 最高级别 | 颜色变量 | 深色 | 浅色 |
|---|---|---|---|
| 强多头 pct ≥ 70 | `var(--up)` 红 | #f04050 | #c02a38 |
| 强多头 40~70 | `var(--gold)` 金 | #f0c040 | #9a6b00 |
| 偏多 | `var(--lyellow)` 淡黄 | #f0dc90 | #8a6d10 |
| 中性 | `var(--lgreen)` 淡绿 | #9cd8ae | #2f7d4f |
| 偏空 / 未收录 | 不着色 | 默认文字色 | 默认文字色 |

**后端零改动**：用的都是行上已有的 `sector_status` / `sector_pct` / `concept_status`
（由 `server.py` 的 `_attach_trend_status()` 一次性附加）。旧的 `ind_t`/`con_t` 只装「偏多/强多头」、不含中性，
不再用于染色。

**弱转强口径（本轮只勘察，未上线）**

统计了 `data_archive/scan/` 全部 10 份竞价打板归档（2026-11-13 ~ 11-26，共 **284 行**），
回看每只票在 `trade_date` 前一日的 K 线：

- 前一日是阴线（close < open）的：**58 / 284 = 20.4%**
- 阴线日的量比明显偏低：VR5 中位 **0.99**（全部票 1.28）、VR20 中位 **0.82**（全部票 1.39）
  —— 多数是**缩量**阴线，真正「放量阴线」是少数
- 阈值命中与次日表现（分母 284）：

| 条件 | 命中 | 占全部 | 次日均涨 | 次日中位 | 次日涨停 |
|---|---|---|---|---|---|
| 阴线 且 VR5≥1.0 | 29 | 10.2% | +4.51% | +3.65% | 4 (14%) |
| 阴线 且 VR5≥1.5 | 10 | 3.5% | +4.98% | +4.17% | 2 (20%) |
| 阴线 且 VR5≥2.0 | 7 | 2.5% | +5.96% | +6.04% | 2 (29%) |
| 阴线 且 VR20≥1.5 | 12 | 4.2% | +5.28% | +4.17% | 2 (17%) |

- 对照：非阴线 226 只 次日均 +5.17%、涨停 24%；阴线 58 只 次日均 +4.78%、涨停 19%
  ⇒ **单纯「阴线」并不更强**，必须叠加放量条件才有区别
- ⚠ 竞价打板本身就要求高开，284 行 `auct_pct` 全部 > 0 ⇒ 「今日竞价红开」在本模式里是恒成立条件，
  不能当额外过滤条件用

**改动文件**：`quant_terminal/terminal.html`（1,540,261 B → 1,541,651 B）、`VERSION`、`CHANGELOG.md`

**验证**：JS 语法检查 24 blocks / 0 failed；`aucNameStyle()` 函数级 10 例全对；
30 个可见行 DOM 与函数返回值逐一比对 mismatch = 0；深/浅两主题实测色值正确；
其它选股模式（普通/反弹/低吸）的简称格 styled = 0，零污染。

---

## v2.390 — 2026-11-26

### 宏观指标：卡片区改成按卡片数自适应分列（消灭下方大片空白）

**需求**（用户 m05922）：「点刷新能抓新数据足够了。看截图，有什么办法可以重新规划一下布局吗，这大面积的空白不好看」

**问题**

原来 `#macro-cards` 写死 `grid-template-columns:repeat(5,minmax(0,1fr))`，**每个分组固定占一整列、竖向堆卡**：

- 利率组 7 张卡（Fed利率 / EFFR / 中债10Y / 美债10Y / 中美利差 / 美债10-2 / LPR1Y）把整行顶到 **479px** 高
- 通胀 3 张、货币 3 张、海外 3 张、增长只有 2 张 —— 其余四列只用到 2~3 行
- 结果：卡片区右侧空一大片，主图被压到只有 **343px** 高

**改法**（5 处，`quant_terminal/terminal.html`）

1. `.macro-col` 由 `display:flex;flex-direction:column` 改成 `display:grid;gap:4px;min-width:0;align-content:start` —— 列数改由 JS 内联指定
2. `#macro-cards` 删掉写死的 5 列，只留 `display:grid;gap:6px;align-items:start`
3. 新增 `function macroColPlan(groups, items)`：枚举总列数 **N = 5..10**，按卡片数比例算出每组应占几列
   - `k = Math.max(1, Math.round(cnt[gi] * N / T))`，上限不超过该组卡片数
   - 行数 `rows = max(ceil(cnt[gi] / k))`、空格数 `waste = sum(k)*rows - T`
   - 打分 `score = waste*10 + Math.abs(sum(k) - 7)*3`，取最小者
   - 返回值 `{k, cols, rows, waste}`
4. `macroRender()` 开头先算 `_plan`，再给容器设 `gridTemplateColumns = repeat(_plan.cols, minmax(0,1fr))`
5. 组循环体改成 `grid-column:span <k>` + 内部 `grid-template-columns:repeat(<k>, minmax(0,1fr))`，组标题 `grid-column:1/-1`

**效果**（实测 1511×883 视口）

| 项 | 改前 | 改后 |
|---|---|---|
| `#macro-cards` 高度 | 479 px | **212 px** |
| `#macro-chart` 高度 | 343 px | **610 px** |
| 总列数 | 写死 5 | 自适应 **7**（利率 3 + 通胀 1 + 货币 1 + 增长 1 + 海外 1） |

卡片区省下的 267px 全部还给主图，窗口高度不变（883px），所有卡片与主图都在一屏内。

**为什么要自适应而不是写死列数**

- 以后往 `INDICATORS` 里加指标，列宽自己会重算，不用再手调 CSS
- 窗口宽度变化时也会重算（N 从 5 试到 10）
- 各组卡片数差距大时（本次利率组 7 张 vs 增长组 2 张）按比例分配，不会出现某列空一半

**已知小瑕疵**

增长组只有 PMI / GDP 两张卡，自适应后那一列底部还会空一格。补一个「社融增速」或「工业增加值」即可填满（尚未做）。

**改动文件**

- `quant_terminal/terminal.html`（1,538,396 → 1,540,261 B，+1,505 字符，CR=0 纯 LF）
- `VERSION` → v2.390
- `CHANGELOG.md`（本节）

**验证**

- `_chk286.py` JS 语法检查：**script blocks = 24 / failed = 0**
- Playwright 实测：`grid-template-columns: repeat(7, minmax(0px,1fr))`；利率组 `span 3`（内部 3 列横排）、其余四组 `span 1`
- 深浅主题均正常（卡片与主图配色不变）
- 只改前端 html，**刷新即生效，不用重启服务**

**数据同步**

本次一并把 `kline_data/` 全量数据推到 GitHub（`kline_data/daily` 5,573 个 + `sector_index` 717 个 + `index_daily` 17 个 + `pe_ratio` 11 个 + `equity_bond` 5 个 + `ths_index` 6 个 + `macro` 21 个 + `dragon_data` 1 个，共 6,332 个文件 420.55 MB），行情从 2026-11-24 推进到 **2026-11-25**。

## v2.389 — 2026-11-26

### 宏观指标：叠加走势线改成多条可选 + 新增「美联储利率周期」

**需求**（用户 m05614）：
1. 「宏观指标里不叠加股市走势线的话也看不出什么东西」—— 要能选**道指 / 纳指 / 上证指数 / 创业板指 / 科创综指**，**选定了才显示**。
2. 「美国降息加息周期这个应该是对股市影响最大的因素了吧，这个能做吗？」

**做了什么**

1. **叠加走势线：一个开关 → 6 个可勾选按钮**（`宏观指标`页标题下第二行）
   - 道指 / 纳指 / 上证指数 / 创业板指 / 科创综指 / 沪深300，**默认只勾「上证指数」**，其余点一下加一条、再点一下去掉。
   - 每条线各自归一到「它自己的第一个有值点」= 相对涨幅%，走右轴，这样 50018（道指）和 3476（上证）不再互相压扁。
   - 配色取 CSS 变量 `--cyan/--bench-1..4/--pink`，浅色主题自动换成深一档的同色系。
   - 日频线对齐到主指标的横轴：取「截至该日最近的收盘价」（月频指标横轴是每月 1 号，精确匹配会全空）。
   - 某条线本地还没数据时按钮置灰；**点它会自动只抓那一个源**（几秒），不用等全量 60 秒。

2. **新增两个指标**（「利率」组，排在最前）
   | key | 名称 | 源 |
   |---|---|---|
   | `us_fed_up` | 美联储目标利率上限 | 纽约联储 EFFR 接口 `targetRateTo` |
   | `us_effr` | 有效联邦基金利率 EFFR | 纽约联储 EFFR 接口 `percentRate` |
   - 数据 2000-07-03 ~ 今天，**6,633 条原始记录**，本地按 2,500 点裁剪落 `kline_data/macro/us_fed_up.csv` / `us_effr.csv`。
   - ⚠ `targetRateTo` 在 **2008-12-15 之前有 2,126 条缺失**（那之前美联储只设单一目标利率，不设区间），代码里回退用 `targetRateFrom`。
   - ⚠ FRED 的 `DFF/DFEDTARU/FEDFUNDS` 三个 CSV **全部 ReadTimeout 25~32 秒**，不能用；`akshare macro_bank_usa_interest_rate` 只到 2025-10-30 且后两条是 NaN，也不用。

3. **政策利率画成台阶、读数改成「上次变动」**
   加息/降息是一条台阶线（`step:'end'`），不是每天波动。所以：
   - 图形：`us_fed_up` / `lpr1y` 用 ECharts `step:'end'`。
   - 卡片上的变化：不再显示「较昨日 ±0.00」这种废读数，改成 **`+0.25 (26-09-17)`** = 上次变动幅度 + 生效日；长期没变显示「长期未变」。
   - 后端 `view()` 对 `step=True` 的指标回溯到「上一个不同的收盘值」算 `chg`，并多返回一个 `chg_date` 字段。

### 定点抓取：`refresh(keys=...)` 真的生效了

改之前 `refresh(keys)` 收了这个参数但**完全没用**（无条件遍历全部 11 个源）。现在：
- `FETCHERS` 每项带第三个字段（该源产出的 key 元组），`_refresh_inner` 按 `keys` 过滤。
- `COMBOS`（中美利差 / M1-M2 剪刀差）若自己的两个输入都没重抓，就从本地 CSV 读出来重算，保证依赖项不空。
- 实测：`refresh(['us_fed_up','us_effr','us_dji','us_ixic','ndx'])` **4.2 秒**（全量要 60 秒），`errors={}`。

### 顺手修掉的精度 bug

`_csv_write()` 原来用 `'%g'` —— **只有 6 位有效数字**，道指 `50018.6992` 会被写成 `50018.7`，纳指 `26214.168` 会被写成 `26214.2`。改成 `'%.6f'` 再去尾零。

### 实测数据（2026-11-26 01:08）

```
us_fed_up   4.00 %  最后变动 +0.25 (2026-09-17)   数据到 2026-11-24
us_effr     3.88 %  数据到 2026-11-24
道指       50018.6992  (2,500 点)     纳指   26214.168  (2,500 点)
上证        3476.47    (2,500 点)     创业板  2183.58    (2,500 点)
科创综指    1317.529   (1,672 点)     沪深300 3,898.24   (2,500 点)
```

### 改动文件

- `quant_terminal/macro_panel.py`：`INDICATORS` 从 16 项 → **18 项**；新增 `BENCHES` 常量、`_f_us_idx()`、`_f_fed()`、`_idx_close()`、`_bench_series()`；`_csv_write` 提精度；`refresh(keys)` 真正生效；`step` 型指标的 `chg` / `chg_date`。
- `quant_terminal/server.py`：`/api/macro_refresh` 的返回语区分「定点抓取」与「全量抓取」。
- `quant_terminal/terminal.html`：`#macro-bench` 按钮条 + `macroBenchRender/macroBenchToggle/macroBenchAlign`；`macroPaint` 支持多线；台阶型卡片读数；`macroRefresh(keys)`。
- `kline_data/macro/`：新增 `us_fed_up.csv` / `us_effr.csv` / `us_dji.csv` / `us_ixic.csv`（各 2,500 点）。

---

## v2.388 — 2026-11-26

### 新增：「市场总览」第 6 个标签页「宏观指标」

**需求**（用户 m05084）：市场总览界面里，在「指数一览」后面加一个「宏观指标」，
具体怎么做先做出来看效果。

**做了什么**

| 区块 | 内容 |
|---|---|
| 16 张指标卡 | 按 5 组竖排：利率 / 通胀 / 货币 / 增长 / 海外 |
| 每张卡 | 简称 · 当前值 · 单位 · 环比变化 · 「数据截止 N 天前」 · 10 年迷你走势 |
| 下方主图 | 点任一卡片切换，日频画折线、月频/季频画 **step 阶梯图** |
| 叠加沪深300 | 右上按钮，按起点归一到百分比，走右轴（双轴都是同起点百分比，可直接比） |
| ↻ 更新数据 | 后台串行抓 11 个源（约 45~60 秒），前端每 4 秒轮询，抓完自动重绘 |

**16 个指标**

- 利率：中国10年期国债、美国10年期国债、中美利差、美债期限利差(10Y-2Y)、LPR 1年期
- 通胀：中国 CPI 同比、中国 PPI 同比、美国 CPI 同比
- 货币：M2 同比、M1 同比、M1-M2 剪刀差
- 增长：中国制造业 PMI、中国 GDP 累计同比
- 海外：人民币汇率(中行美元牌价)、费城半导体指数(SOX)、纳斯达克100

**为什么这样设计**（与用户 m05026 讨论定下的四条）

1. **本地存档优先**：序列落 `kline_data/macro/<key>.csv`，页面只读本地文件 ⇒ 秒开、
   断网可看、akshare 挂了也不影响。抓取是单独的「↻ 更新」动作，不在渲染路径上。
2. **月频一律 step 图**：两次发布之间真实值"未知且不变"，折线插值会造出不存在的中间走势。
3. **显示「数据截止」而不是「抓取时间」**：宏观数据滞后 1~2 个月很常见
   （美国 CPI 现在还是 9 月的数据），拿旧值当现值是最容易犯的错。
4. **每个源独立 try**：一个接口挂了只影响它自己，不拖垮整页。

**数据源的两个变化（如实记录）**

- **美元指数(DXY) 没有任何可用的免费历史源** —— 实测：新浪只有当日快照（`hq.sinajs.cn/list=DINIW`）、
  腾讯 `usDXY` 的 day 数组为空、FRED 超时、stooq 人机校验、yahoo 403、
  `ak.futures_foreign_hist('DX')` 只到 2019-05-07、东财 `push2his` 从 2026-11-25 起对本机 IP
  主动断连（多镜像 × 多参数 10/10 全失败）。
  ⇒ 这一项换成**人民币汇率（中行美元牌价）**，对 A 股更直接（外资流入/流出压力）。
- 纳指100 改用 `akshare index_us_stock_sina('.NDX')`。

**抓取层的两个坑（已在代码里修掉）**

- **akshare 底层 `py_mini_racer` 不是线程安全的**：`ThreadPoolExecutor` 并发调多个接口会让
  整个进程**段错误**（无 traceback）。⇒ `refresh()` 改成串行 for 循环。
- **服务是 pythonw 起的 ⇒ `sys.stdout` / `sys.stderr` 是 `None`**，而 `bond_zh_us_rate` /
  `macro_china_lpr` / `macro_global_sox_index` 三个源内部有 tqdm 进度条会往 stdout 写
  ⇒ `AttributeError: 'NoneType' object has no attribute 'write'`。
  实测：命令行跑 16/16 全过，服务内跑只有这 3 个失败 —— 完全对得上。
  ⇒ 抓取期间临时塞一个黑洞写入口，抓完还原。

**新增接口**

- `GET /api/macro_panel` —— 读本地 CSV 返回 16 项 + 沪深300（不发网络请求）
- `POST /api/macro_refresh` —— 起后台线程抓取，立刻返回；自带 300 秒卡死自愈

**改动文件**

- `quant_terminal/macro_panel.py`（新增，约 600 行）
- `quant_terminal/server.py`（+3 处：import / 两个路由）
- `quant_terminal/terminal.html`（+1 个标签页、+1 个 pane、+1 套 CSS/JS）
- `kline_data/macro/*.csv` + `_meta.json`（首次数据，16 个序列）

---

## v2.387 — 2026-11-25

### 修复：竞价打板「自动任务」把结果写死进 4 线档

**症状**（用户报告）：在 3 线档下跑出来的竞价打板结果，切到 4 线档能看到；
再切回 3 线档却变成上一次（甚至前一天）的旧列表，今天的列表「留在 4 线档回不来」。

**根因**：界面上的「竞价打板」有两条入口 —— 手动点按钮、以及每天 09:27:20 的自动任务。
手动入口的档位是前端按当前下拉框传的（`/api/scan/start?lines=N`），没问题；
但自动任务那条路（`server.py` 里的 `_auto_scan_auction()`）把档位**写死成了 `'4'`**：

```python
t = threading.Thread(target=run_scan_async, args=('auction', '4', 'auto'), daemon=True)
```

于是不论界面停在哪一档，09:27 的竞价结果一律落进 4 线档的缓存槽
（`quant_terminal/scan_cache.json` 的 `slots.auto.auction['4']`），归档文件名也一律是 `_auto4.json`。
切回 3 线档时读的是 `['3']` 槽，里面还是上一次手动扫描的旧数据。

**改法**：档位改为读前端心跳上报的当前档位，不再写死。
—— `auto_task.ui_lines()` 这个通道本来就有（前端每 10 秒 `/api/status?lines=N` 上报一次，
刷上级行业时也用它），这次只是让竞价自动任务也走同一条路：

```python
_ln = str(auto_task.ui_lines() or '4')
if _ln not in ('3', '4', '5', '6'):
    _ln = '4'                      # 兜底: 页面刚重启还没上报心跳
t = threading.Thread(target=run_scan_async, args=('auction', _ln, 'auto'), daemon=True)
```

不新增任何前端改动，扫描本身的逻辑（`auction_scan.scan()`）与档位无关，一个字没动。

### 存量数据

已经错落到 4 线档槽里的历史结果**保留原样**，不做自动搬迁：
`data_archive/scan/` 里的归档是 9:27 那一刻的真实记录，改它的 `lines` 字段等于篡改回测底稿。
本次只针对用户报告的那一份（`2026-11-25` 22 只），在 `scan_cache.json` 里把它**复制**了一份到
3 线档槽（`slots.auto.auction['3']`，只改该槽自己的 `lines` 标记为 `'3'`），4 线档槽原封不动。
归档文件一个字节都没改。

以后若再遇到，处理原则：**缓存槽可以复制，归档永远不动。**

### 改动文件

- `quant_terminal/server.py`（`_auto_scan_auction()` 档位取 `auto_task.ui_lines()`）
- `VERSION` → `v2.387`

## v2.386 — 2026-11-25

### 新增：设置界面「数据同步」按钮

开源版的仓库是「代码 + 数据」两部分。以前只有「更新版本」一条通道，它会把代码和数据一起拉，
而很多用户多日不需要更新代码、只想补最新行情 —— 每次都要整仓更新，没必要。

现在设置界面「检查更新」前面多了一个 **「数据同步」** 按钮，三个按钮分工：

| 按钮 | 拉什么 | 要重启吗 |
|---|---|---|
| 数据同步 | **只拉行情数据**（`kline_data/` + `dragon_data/`），代码与配置一个字节都不动 | 不用，刷新页面即可 |
| 检查更新 | 只查版本号（走 HTTP，不需要本机装 git） | —— |
| 更新版本 | 代码 + 数据**全部同步**（git 副本走 `git pull`；非 git 副本走 zip 覆盖） | 需要，关闭终端重新双击启动 |

### 实现

后端新增 `POST /api/version/data_sync` → `_do_data_sync()`，两条通道：

- **git 副本（快）**：`git fetch` → 用 `git show origin/main:kline_data/index_daily/SH000001.csv`
  读远端数据日 → 降级护栏 → `git diff --name-only origin/main -- kline_data dragon_data`
  拿变更清单 → `git restore --source=origin/main --worktree -- kline_data dragon_data`
  **只改工作区，不暂存、不移动 HEAD**（用户本地若有自己的提交完全不受影响）。
  实测 1.2 秒。
- **非 git 副本（走 zip）**：先 HTTP 预检远端数据日，相同就 1 秒返回、**不再下 143 MB 整包**；
  真的落后才下载 codeload zip，只解 `kline_data/` 与 `dragon_data/`。
  实测「已是最新」1.1 秒；真的补 1 个文件 25 秒（下载整包 142.7 MB）。

三条护栏：

1. **数据降级保护**：本地数据日比远端还新（自用版比 GitHub 多跑几天）⇒ 一个字节都不写；
2. **不碰代码**：`_data_is_data()` 只认 `kline_data`/`dragon_data` 下的数据文件，
   且显式排除 `.py`（这两个目录里混着 `import_ths_snapshot.py` / `fetch_holder_num.py` 两个脚本，绝不能覆盖），
   同时不动 `VERSION`、`data_sources.json`、`concept_blocklist.txt` 等任何配置；
3. **落盘后清进程内缓存**：`_clear_data_caches()` 把交易日历 `_CAL_CACHE`、板块/概念均线
   `_SECTOR_MA_CACHE`、`regime_scan._C`、`mcap/turnover/macro_daily/pe_ratio/equity_bond/board_rank`
   等十几个模块级缓存一次性清掉，否则刷新页面还是旧数字。

### 修掉的两个 bug

- `git diff HEAD origin/main` **看不见工作区改动**（它只比提交树）：把某只票改回上一版后仍报「已是最新」。
  改成 `git diff --name-only origin/main -- kline_data dragon_data`（与工作区比）。
- 数据同步成功后原来还会 800 ms 后调一次版本检查，把刚显示的「已同步 N 个文件」直接刷掉，
  用户永远看不到同步结果。数据同步不改代码版本，那次检查已去掉。

### 改动文件

- `quant_terminal/server.py`：新增 `_data_is_data` / `_data_last_date` / `_zip_data_date` /
  `_clear_data_caches` / `_do_data_sync`；`_up_zip_update` 增加 `want` 参数（`code` / `data` / `all`）
- `quant_terminal/terminal.html`：`#ds-ver-box` 加「数据同步」按钮 + `dsDataSync()`；
  「更新版本」及 `#ds-ver-git` 两处提示文案改为「代码与数据一起覆盖」

## v2.385 — 2026-11-25

### 修的问题

「市场总览 → 星期效应对比 / 假期效应」那块，点右上角的 **↻ 重算** 之后**不会更新** ——
必须按 F5 刷新整个页面才能看到新数据。

两块共用同一份「最近 1000 个交易日」的数据（`REG.wdRows`）。原来有两个守卫把它锁死了：

1. `regWdLoad()` 里 `if (REG.wdRows.length >= 500) return;` —— 一旦拿到 1000 天，这一份数据**永不重拉**；
2. `regLoad(true)`（也就是「↻ 重算」）只重算上面那几张区间卡用的 250 天，**从不动 `REG.wdRows`**。

于是「↻ 重算」看起来在转圈，下面这两块的数字永远是打开页面那一刻的。

### 改法

不做「重算时再拉一次 `days=1000&force=1`」—— 实测那会从头扫一遍全市场 CSV，`_compute(1025)` 要 **23.5 秒**，
而「↻ 重算」本来已经重算过一次 250 天（11.7 秒），再叠 23 秒不可接受。

改成**纯内存尾部合并**，分两步：

- `regWdMerge(fresh)`：把「↻ 重算」刚算出来的那 250 天并进 1000 天数组，同一日期以后算的为准，
  再按日期排序、截到最近 1000 条（接口上限）。历史日期的强弱状态只由 K 线决定、不会变，
  所以合并结果与整段重算**逐格一致**（实测指纹：合并后 1000 行 `hsum=686131670`，
  Python 侧 `_compute(1000)[-1000:]` 也是 `686131670`，五态分布完全相同）。
- `regWdSync()`：顶部区间卡重画时（`regRenderAll` 开头）顺手对齐一次 —— 覆盖「点上方的周期按钮」
  和「切走再切回来」这两条路，现在都会把新数据带进屋。

### 一个方向保护（重要）

开机时上面那几张卡会先读 `data_archive/window/regime_250` 存档秒显，那份存档可能是几天前的；
而 1000 天那份是刚算的。如果无条件合并，就会拿**旧的**覆盖**新的**（同一天的 `phase` 是整段重算出来的，
窗口变了值可能变）。所以 `regWdSync()` 里加了一条：**只有上面的卡尾日严格新于 1000 天数组尾日才合并**，
否则一律不动。实测：把上面截成更旧 → 1000 天数组纹丝不动；把 1000 天砍掉最后一天 → 自动补回。

同时 `regWdLoad(force)` 加了 `force` 参数，强制路径可以绕过 500 天守卫。

### 改动文件

- `quant_terminal/terminal.html`：新增 `regWdMerge()` / `regWdSync()`（挂在 `window` 上）；
  `regLoad` 成功分支 `if (force) regWdMerge(d.rows || []);`；`regRenderAll()` 开头 `regWdSync();`；
  `regWdLoad` 签名加 `force`

### 顺带说明（不是 bug）

「↻ 重算」会调到 `/api/regime?days=250&force=1`，这个请求会把磁盘上的 `regime_cache.json`
**短暂缩成 275 行**（`_compute(max(days, DAYS_DEF))` 的原设计：只算 250 天 + 25 天预热）。
下一次不带 force 的请求会补回来。数据不会丢，只是那一刻文件小了一圈。

---

## v2.384 — 2026-11-24

### 新增

「市场总览 → 星期效应对比」标题右侧加了两个切换按钮：**星期效应对比** / **假期效应**，
点哪个下面就显示哪一块。同时把标题后面那一长串灰色说明文字整个删掉了（口径都挪进浮窗）。

### 假期效应是什么

回答两个问题：**放假前人们会不会先卖（砸盘）？放假回来买不买？**

口径刻意放宽到「任何一次休市」都算一次小周期 —— 不止春节国庆，普通周末也算：

- 相邻两个交易日的自然日差 `> 1` 就算一次休市；差 2 天 = 单日假，差 3 天 = 普通周末，差 ≥4 天 = 多日长假
- 节前第 1 日 = **休市前最后一个交易日本身**（含在内），节前第 2 日 = 它往前一个交易日
- 节后第 1 日 = 休市后第一个交易日，节后第 2 日 = 再往后一个
- 冲突日（既是上一个休市的节后、又是下一个休市的节前）→ **一律按节前算**，节前优先级高

### 界面

三张卡：近 250 / 近 500 / 近 1000 交易日（`/api/regime` 接口上限 1000 天，所以第三张不是「全部历史」）。
每卡四行槽位 + 一行「全窗口」基线；三列 = 个股涨% / 指数涨% / 强+偏强%。
染色：与同卡「全窗口」基线比，**差 ≥2 个百分点**才染色（好=红 坏=绿），否则灰色。
底部一条四格拆开看：纯普通周末·节前/节后、纯多日长假·节前/节后（只统计来源单一的样本，不重复计数）。

### 数据结论

- **把普通周末算进来，净放假效应基本是 0**。250/500 档节前两日 vs 同为周四周五，差 0.2~0.3pp，双尾 p=1.0000；
  节后两日 vs 同为周一周二，差 0.9~1.6pp，p=0.70~0.84。样本多了 7 倍，效应反而消失了 ——
  原来看到的「节前弱、节后强」绝大部分是**星期效应**（周四最弱、周一偏强），不是放假。
- 真正的效应只在**多日长假**：250 档纯多日假 节前个股涨 39.3% → 节后 66.1%（差 27pp），
  而纯普通周末只差 4pp（44.1% → 48.4%）。
- 可用的信号只有一条：**多日长假的节后偏强**（500 档节后两日 强+偏强 60.3%，基线 52.0%，p=0.0113），
  以及**长假前不容易出强势**（节前第 2 日强势占比在两档都偏低）。

### 改动文件

- `quant_terminal/terminal.html`：`REG_WD.tab` + `regWkTab()`；原四卡循环整体搬进 `regWkBody(rs)`（循环体未改）；
  新增 `regHolGapDays / regHolGaps / regHolMark / regHolAgg / regHolCol / regHolPick / regHolBody`；
  `regWdFsCalc` 改成按 tab 自适应（假期效应 3 卡 3 列 vs 星期效应 4 卡 5 列，字号各算各的）

---

## v2.383 — 2026-11-24

### 改的问题

「市场总览 → 星期效应对比」这张表原来只能说个方向，看不清量。三处毛病：

1. **每星期样本数不等** —— 30 交易日窗口里周一是 6 天、周五可能只有 5 天（节假日分布不均），
   分母不同 ⇒ 每格的真实分辨率是 100/6=16.7 与 100/5=20 混在一起，横着比就失真。
2. **百分比数字全是灰色** —— 不管是 33% 还是 3%，颜色一样，一眼看不出哪些格子真的突出。
3. **格子里写的是 `50→33%` 两段历史**，本期的占比反而看不清；而差值被四舍五入成整数
   （`toFixed(0)`），2.4 显示成 2，再加个 `≈` 前缀，等于把「有信号」和「没信号」糊成一团。

### 改法

**① 等样本取样（`regWdTake`）**

五种星期各自排一条日期链，链尾 k 个 = 本期窗口，再往前 k 个 = 上一期窗口（`k = 窗口天数 / 5`）：

| 档位 | 每星期样本 | 本期 + 上一期合计 |
|---|---|---|
| 30 交易日 | 各 6 天 | 12 天 |
| 60 交易日 | 各 12 天 | 24 天 |
| 120 交易日 | 各 24 天 | 48 天 |
| 250 交易日 | 各 50 天 | 100 天 |

- **多余的自然摘掉**（只取链尾）；
- **不足的自动往前补**（某星期因长假历史上出现得少时，往前多取几天凑满 k 天）；
- 五个星期的分母从此**完全相同**，横着比才有意义；
- 某星期历史总量不足 `k*2` 天时，该档整卡片显示「历史不足」提示，不硬凑。

**② 格子里改成双行**

```
33.3%     ← 大字: 本期占比（按区间染色）
−16.7%    ← 小字: 较上一期的变化（好=红 坏=绿）
```

- 一律带正负号（`+` / `−` / `±`），**去掉了 `≈`**；
- 数字**最多一位小数**，末尾 `.0` 自动省掉（`17` 而不是 `17.0`，`2.4` 保留一位）。

**③ 占比按区间染色（`regWdPctColor`）**

| 列 | ≤10% | ≤15% | <20% | =20% | >20% | ≥25% | >30% |
|---|---|---|---|---|---|---|---|
| 强势 / 偏强 | 绿 | 绿 | 绿 | 绿 | 黄 | 橙 | 红 |
| 偏弱 / 弱势 | 红 | 橙 | 黄 | 绿 | 绿 | 绿 | 绿 |

- 强势/偏强：占比越高 = 这个星期越偏多 ⇒ `≤20%` 绿、`(20,25)` 黄、`[25,30]` 橙、`>30%` 红；
- 偏弱/弱势：占比越低 = 这个星期越偏空 ⇒ `≤10%` 红、`(10,15]` 橙、`(15,20)` 黄、`≥20%` 绿；
- **震荡列统一淡黄**（没有好坏方向，不参与分档）；
- 两套色温统一到 A 股习惯：**红 = 偏多（好）、绿 = 偏空（坏）**。

**④ 悬停浮窗保持原样**，照旧显示上一期 / 本期 / 变化 的完整明细，
另加「1 个交易日 = N 个百分点」，噪声提示（变化不到一天的量）只在浮窗里出现，不再污染格子。

### 实测

| 检查项 | 结果 |
|---|---|
| 四档每星期样本数 | 6 / 12 / 24 / 50 天，**完全相等** |
| 120 档周二（原来 44.0% vs 25 天） | 上一期偏强 0.0%（24 天）→ 本期 45.8%（24 天），变化 **+45.8** |
| 30 档周一强势 | 33.3%（红）+ 差值 −16.7%（绿） |
| 250 档分辨率 | 100/50 = 2 个百分点/天，故数值都是偶数 |
| JS 语法 | 24 个 script 块，0 失败 |

> 等样本口径与原来「末尾连续 n 天」口径**数值会略有出入**，这是预期内的 ——
> 原来分母不等，横着比本来就不严谨。四档（30/60/120/250）请一并看。

---

## v2.382 — 2026-11-24

### 修的问题

**同一个项目，不同均线档位显示的「概念数量」不一样**：3 线 351 个、4/5 线 289 个、6 线 324 个。
屏蔽名单（`quant_terminal/concept_blocklist.txt`，102 条）本该对所有档位一视同仁，
数量必须处处相同。

### 三个根因

| # | 位置 | 原因 |
|---|---|---|
| 1 | `engine.py` `PERSIST_LINES = ('4','5','6')` | **3 线档从来不写 `ma_baseline.json`**，只能每次现算；另外三档有持久基线 |
| 2 | `server.py` `/api/concept_ma` | 命中基线快照 `results = snap_rows` **直接返回、不重算**。而基线是**屏蔽名单改之前**算的 ⇒ 一直吐 351 / 324 |
| 3 | `terminal.html` `loadConceptMA(lines, force, live)` | 非 `force` 非 `live` 时**先读 `data_archive/window/trend_concept_N.json` 旧存档**，直接画图返回，永远轮不到接口现算 |

三者叠加：谁被 `force=1` 刷过谁就新，没刷过的继续显示旧数字 —— 于是四档各说各话。

### 改法（三道闸，都在后端，前端不用动）

1. **名单变更即清缓存**（`engine.py` `load_concept_blocklist()`）
   名单文件 `mtime` 一变就调 `_sector_ma_cache_clear()`。改 `concept_blocklist.txt` 后
   全链路立刻用新名单，**不用重启、不用手动 force 每一档**。

2. **接口一致性闸**（`server.py` `/api/concept_ma`）
   拿到基线快照后，按**当前**（已过滤）概念集合校验一遍：把 `con_map` 聚合成
   `{概念名: 成分股数}`，取 `成分 >= 5` 的作为 live 集合（与 `analyze_concept_ma()`
   里的 `valid` 过滤逐字一致）。**条数不同 或 名字集合不同** ⇒ 丢弃快照、改走现算。

3. **存档一致性闸**（`server.py` `/api/snapshot`，仅 `trend_concept_` 前缀）
   同一套比对，不符就返回：
   `{'ok': False, 'error': '存档已过期(概念名单已变更), 正在重算'}`。
   前端看到 `ok:False` 自然回落到 `/api/concept_ma` 现算 —— 旧存档再也糊不住人。
   `trend_sector_*` / `trend_parent_*` 不受影响。

### 效果

- 3 / 4 / 5 / 6 线**四档一律 289 个概念**（`concept_map.csv` 5,588 行聚合，成分 ≥5 只的正好 289）
- 屏蔽名单还是那 **102 条**；本版**一条概念都没增删**，纯粹修同步
- 之后再改 `concept_blocklist.txt`，四档会一起跟上，不会又裂开

### 实测

| 项 | 结果 |
|---|---|
| `/api/concept_ma?lines=3/4/5/6` | 全部 `total=289` `len=289` `uniq=289` |
| `/api/snapshot?name=trend_concept_3/4/5/6` | 全部 `ok=True` `n=289` |
| 存档闸 · 条数不符（289→269） | `ok=False` `存档已过期` ✔ |
| 存档闸 · 条数相同名字不同 | `ok=False` ✔（是集合比对，不只比条数） |
| `trend_sector_4` 存档 | `ok=True` `n_sectors=257` **不受影响** ✔ |
| 名单加「钒电池」（免重启） | 立刻 288 且该名字消失；还原即回 289 ✔ |
| 端到端：把基线的 `concept['4'].cur` 砍到 300 后重启 | 接口仍返 `total=289`（闸生效，丢弃快照现算）✔ |
| JS 语法 | 无 js 改动；两 py 文件 `py_compile` OK |

---

## v2.381 — 2026-11-24

### 本版改动

星期效应对比 · 表头「震荡」对齐修正。

| 项 | 改前 | 改后 |
|---|---|---|
| 表头对齐 | 「震荡」单独 `text-align:center`，其余四个右对齐 | 五个表头一律 `text-align:right` |
| 观感 | 震荡比数据列左移半个列宽，挤向偏强、距偏弱远 | 每个表头都压在自己列的右侧，与下方数字同轴 |

**为什么只改对齐不改列宽**：震荡那一列的数据格本来就是 `text-align:right`，
只有表头被特殲设成 `center`。对齐方式不一致时，同一列的表头与数字不同轴，
可视上就像“震荡”挤到了偏强那一栏。列宽本身是均分的，没有问题。

### 实测（真实 8799 窗口，通过 CDP 9222 接管）

| 项 | 值 |
|---|---|
| 视口 | 1707 × 1043（DPR 1.5，对应物理 2560 × 1600） |
| `--wfs` | 15.9px |
| 四个表头实测 x 区间 | 强势 257–319 / 偏强 319–381 / 震荡 381–442 / 偏弱 442–504 / 弱势 504–566 |
| 与数据列同轴 | 逐列 `left`/`right` 完全一致 |
| 横向 / 纵向溢出 | 均为 0 |
| 主题 | 深色 `--purple #a080f0` / 浅色 `#6544bd` 均正常 |

### 改动位置

| 文件 | 位置 |
|---|---|
| `quant_terminal/terminal.html` | `regWdEffect()` 内表头 `<th>` 拼装处（原 `(st === 'range' ? 'center' : 'right')`） |

## v2.380 — 2026-11-24

### 本版改动

市场环境 · 星期效应对比模块整体放大, 并把「状态时间轴」从前端隐藏。

| 项 | 改前 | 改后 |
|---|---|---|
| 状态时间轴 | 占 84px | `display:none`（函数体整段保留, 想恢复删掉 `display:none` 即可） |
| 星期效应模块高度 | 195px（固定） | 887px（`flex:1 1 auto` 撑满剩余空间） |
| 主数字字号 | 8px 固定 | **24px**（随窗口自适应 10~34px） |
| 星期列 / 表头 | 9px / 9px | 22px / 19px |
| 上下留白 | 文字顶在上沿, 行间大片空白 | 垂直居中, 上下对称（实测 padTop=padBottom=51px） |

### 自适应字号

新增 `regWdFsCalc()` / `regWdFsSync()` / `regWdWatch()` 三个函数, 由 `--wfs` CSS 变量驱动全部字号:

- 宽度约束 `fw = cellW / 4.2`（"43→33%" 六个字符 ≈ 3.6em, 留余量）
- 高度约束 `fh = rowH / 3.2`（每格上下两行字）
- 取两者较小值, 夹在 **10~34px** 之间
- `ResizeObserver` 监听容器尺寸, 只在 `W×H` 真的变化时才重算（避免死循环）
- 星期列宽度也跟着字号走: `width:calc(var(--wfs)*2.2)` —— 固定 34px 时大字号下「周一/49天」会被截断 6px

实测：2560×1598 窗口 → 24.1px；缩到 1600×900 → 11.1px，两种尺寸下均无横纵向溢出。

### 状态时间轴的恢复方法

`terminal.html` 里搜 `reg-timeline-box`, 把 `style="flex:0 0 auto;display:none"` 改成 `style="flex:0 0 auto"` 即可。`regTimeline()` 函数及 `regRenderAll()` 里的调用一行都没删。

### 数据口径（未变）

窗口按**交易日**计, 30/60/120/250 四档, 固定不随上方区间按钮联动。着色按好坏（好=红 坏=绿 震荡=淡黄）, `≈` 表示变化不足 1 个交易日的量（噪声）。

---

## v2.379 — 2026-11-24

**市场环境页新增「星期效应对比」模块**（用户 m02203 → m02271 → m02432）。
四个固定窗口并排，看同一个星期几在「近 N 个交易日 vs 前 N 个交易日」之间，
强势/偏强/震荡/偏弱/弱势的占比各变了多少。

### 一、为什么加这个

先做过一轮统计（1000 个交易日、2022-10-11 ~ 2026-11-23）：

| 星期 | 交易日 | 强势 | 偏强 | 震荡 | 偏弱 | 弱势 | 平均分 |
|---|---|---|---|---|---|---|---|
| 周一 | 197 | **33.0%** | 21.8% | 8.1% | 12.7% | 24.4% | **52.4** |
| 周二 | 203 | 23.6% | 24.6% | 11.8% | 15.3% | 24.6% | 50.1 |
| 周三 | 202 | 23.8% | 22.3% | 12.4% | 17.8% | 23.8% | 49.9 |
| 周四 | 202 | 22.8% | 18.3% | 10.4% | 19.8% | 28.7% | 46.8 |
| 周五 | 196 | 24.0% | 18.4% | 13.3% | 13.8% | **30.6%** | 47.4 |

- 整体卡方 18.40 / dof 16 / **p = 0.3010，整体不显著** —— 只有「周一强势率」单独站得住
  （65/197 = 33.0% vs 其余 23.5%，z = 2.73，**p = 0.0063**）。
- 周四弱势 28.7%（p = 0.40）、周五 30.6%（p = 0.14）都**不显著**，别当成规律用。
- 周一均分 +3.85（置换检验 p = 0.0551）；年内去均值后仍 +3.09，5 年里有 4 年同号。
- 独立口径复核：上证周一平均 +0.117%、上涨日占比 57.9%（五天最高）。

### 二、模块怎么设计的

- **四档窗口 30 / 60 / 120 / 250**（各档都是「近 N vs 前 N」）。原稿是 20 日起，
  用户改成 30 —— 20 个交易日分到 5 个星期只有 4 个样本，抖得没法看。
- **常驻显示，不与顶部「1 年 / 2 年 / 全部」联动**。四张卡是固定尺子，跟着按钮变会自相矛盾。
  模块自己拉一次 `days=1000`（走 regime_cache.json，热缓存秒回），与顶部区间互不干扰。
- **口径 = 差值（A 方案）**：格子里上面一行是 `前值→近值`，下面一行是变化 = 近 − 前（百分点）。
- **染色按好坏**：A 股红涨绿跌，所以
  强势/偏强变多 → 红；偏弱/弱势变多 → 绿；震荡统一淡黄，幅度越大越深（6 个百分点满档）。
- **全部按交易日计**，不含周末与节假日。窗口 = `rows.slice(-N)` 即最后 N 个交易日。

### 三、分辨率门（这一条最容易被忽略）

30 个交易日分到 5 个星期，**每个星期只有约 6 个样本 —— 差 1 天就是 16.7 个百分点**。
给这种量级标红标绿，等于把量化噪声当信号。所以：

- 每格先算 `res = 100 / min(近样本数, 前样本数)`（n=6 → 16.7pp，n=50 → 2pp）
- `|变化| < res` 时：**不着好坏色**（转灰），数值前缀用 `≈` 而不是 `+`/`−`
- tooltip 里直接写明「这个变化不到一天的量，属噪声」
- 星期列下方标出样本数（如 `6天`），鼠标悬停给出「1 个交易日在此格 = 16.7 个百分点」

实测：30 交易日档 25 格里 17 格判为噪声；120/250 档只有 5-6 格。
**窗口越短越该看灰色，而不是看颜色** —— 这是这个模块的设计意图。

### 四、实现位置（全部在 `quant_terminal/terminal.html`）

| 位置 | 内容 |
|---|---|
| `#mkt-pane-regime` 内 | `<div id="reg-wd-box">` 容器，紧跟 `#reg-cal-box` 之后 |
| `REG` 对象 | 加 `wdRows` / `wdLoading` / `wdErr` 三个字段（模块专用，与 `REG.rows` 解耦） |
| 新增函数 | `regWdLoad()` / `regWdWeekday()` / `regWdStat()` / `regWdCell()` / `regWdColor()` / `regWdEffect()` |
| 挂载 | `regRenderAll()` 里 `regCalendar(rs)` 之后调 `regWdEffect(rs)`；`window.regWdEffect` |

### 五、踩过的两个坑

1. `/api/regime?days=250` 只回 250 行（`regime_scan.py:444 _ensure()` 里 `return rows[-days:]`），
   250 窗口那张卡永远「历史不足」→ 改成模块自己拉 `days=1000`。
2. 本终端把 `title` 单向搬进 `data-bs-tip`（`bsConv()`，v2.131），
   写 `title="..."` 的气泡会丢 → 新代码一律直接写 `data-bs-tip`。

## v2.378 — 2026-11-24

**概念板块再屏蔽 35 个（人工圈选第二批），可见概念 324 → 289**（用户 m01972 → m02032）。

### 一、这一批和前一批的区别

v2.377 是**统计判据**筛出来的（近 720 个交易日从未进概念涨幅榜前 10）。
这一批是**用户人工逐个遍览 324 个概念后圈选**的，没有任何统计阈值 —— 所以单独列成「档5」，
并在文件里逐条标注了对应清单序号，便于将来复查。

### 二、屏蔽清单（35 个）

| 类型 | 概念 |
|---|---|
| 地域/政策一次性题材 | 西部大开发 · 新疆振兴 · 横琴新区 · 上海自贸区 · 黑龙江自贸区 · 天津自贸区 · 中俄贸易概念 |
| 泛国企改革标签 | 央企国企改革 · 上海国企改革 · 深圳国企改革 · 中字头股票 |
| 传统行业/无叙事 | 烟草 · 新型烟草(电子烟) · 代糖概念 · 牙科医疗 · 土地流转 · 移动支付 · 互联网保险 · 知识产权保护 · 数字水印 |
| 蹭大厂名但无独立催化 | 宁德时代概念 · 蚂蚁集团概念 · 抖音概念(字节概念) · 小红书概念 |
| 低频联动/事件型 | 核污染防治 · 俄乌冲突概念 · 三胎概念 · 统一大市场 · ETC · 人脸识别 · 光伏建筑一体化 |
| 其他 | 长安汽车概念 · 数字乡村 · 化债概念(AMC概念) |

### 三、产生了什么效果

- 屏蔽名单 **67 → 102 条**，`concept_blocklist.txt` 3,041 → 4,968 B
- 终端可见概念 **324 → 289 个**（`load_industry_concept_maps()` 实测）
- `ma_baseline.json` / `trend_data.json` 四档快照全部刷成 289（`GET /api/concept_ma?lines=4&force=1` 一条命令搞定，**不用重启**）
- 重跑竞价打板扫描：`total_results=23`、`auction_refs=6` 均不变，**新结果里 35 个屏蔽词命中 0 处**
- 归档 `data_archive/scan/auction_*.json` 零污染（rows 23 / verdict=ref 0 / info 不含 refs）

### 四、怎么释放（用户明确关心这条）

`quant_terminal/concept_blocklist.txt` 就是「已屏蔽概念」的唯一目录，**分 5 档、每档带注释说明判据**：

| 档 | 条数 | 含义 |
|---|---|---|
| 档1 | 16 | 纯结构性标签（融资融券/深股通/沪股通/次新股…），无叙事 |
| 档2 | 18 | 僵尸旧题材（赛马概念/共享单车/元宇宙/区块链…） |
| 档3 | 6 | 成分股 >1000 只的大杂烩（国企改革/人工智能/新能源汽车…） |
| 档4 | 27 | 近 3 年零焦点题材（v2.377 统计判据） |
| 档5 | 35 | 人工圈选第二批（本版） |

**释放 = 从文件里删掉那一行** —— 读取层按 mtime 失效缓存，同一个进程下一毫秒就读到，
**不需要重启 8799，也不需要重导 `concept_map.csv`**（map 铁律：屏蔽只发生在读取层，
`concept_map.csv` 永远是全量 390 个概念的真相源）。

唯一注意：删行之后**概念趋势面板的条数不会立刻变**，因为 `/api/concept_ma` 吃的是
`ma_baseline.json` 快照。要让面板也立刻反映，访问一次
`GET /api/concept_ma?lines=4&force=1`（约 15 秒重算全档）。

### 五、判读陷阱（留给将来的自己）

- **「进榜次数少」≠「没炒过」** —— 更常见的原因是成分股太多拉不动（西部大开发 631 只、
  锂电池 613 只、军工 553 只）。屏蔽这类会丢掉「资金正在往这个方向走」的信息。
- **反之，进榜次数多也可能不可炒** —— 金属锌/铅/铜、玉米、猪肉、养鸡、草甘膦、芬太尼
  这类纯周期/农产品，进榜是蹭大宗商品，需要人工判断而不是看次数。

---

## v2.377 — 2026-11-24

**概念板块再屏蔽 27 个「3 年零焦点」题材**（用户 m01589 → m01696 → m01777）。

### 一、怎么判的

用户原话：「筛选出市场真正可能会炒作的概念板块，很多概念几乎只能认为是干扰项」，
随后澄清目标不是预测明天涨什么，而是**把几乎不可能被炒的题材半永久屏蔽掉**。

前两版判据都被实测否掉了：

| 判据 | 结果 |
|---|---|
| 「有没有涨停」 | ❌ 零区分度。351 个概念**每一个**都出现过 ≥4% 的单日涨停率（普涨日全市场 150+ 涨停，随机一篮子也能算出 2-3%） |
| 「成分股 ≥400 只 = 大杂烩」 | ❌ 判错。人形机器人 499 只却 51 次进前 10、最好名次第 1；商业航天 505 只 17 次；低空经济 509 只 15 次 |

最终判据：**能不能冲上当日概念涨幅榜前 10 名** —— 炒作的定义就是成为当天焦点。
数据源 `kline_data/sector_index/TI*.csv`（同花顺概念指数，已验证 = 成分股等权平均，误差 0.00），
取近 720 个交易日（2023-12-01 ~ 2026-11-23），每日按相对上证超额排名。

### 二、三档名单（只保留钒电池）

- **A 档 13 个**（3 年内连前 5% 分位 ≈ 前 17 名都没进过）：粤港澳大湾区 / 一带一路 / 腾讯概念 / 创投 / 雄安新区 / 智能家居 / 数字经济 / 物联网 / 碳中和 / 小米概念 / 乡村振兴 / 京津冀一体化 / 独角兽概念
- **B 档 10 个**（前 5% 只 1-2 次）：充电桩 / 人民币贬值受益 / 医疗器械概念 / 长三角一体化 / 智慧城市 / 3D打印 / 储能 / 比亚迪概念 / 百度概念 / 共同富裕示范区
- **C 档 4 个**（前 5% 有 3-7 次但从未进前 10）：光伏概念 / 安防 / 数据要素 / 阿里巴巴概念
- **保留**：钒电池（成分 38 只、前 5% 有 7 次）—— 用户人工判断保留

⚠ **准确含义是「近 3 年再未成为过当日市场焦点」，不是「从没炒过」**：
反查 5 日累计超额 ≥8% 的连续行情，17 个候选里 **14 个在 2021-22 年确实有过**
（储能 9.81%、充电桩 10.90%、粤港澳大湾区 11.03%、雄安新区 9.32%、乡村振兴 10.41%、
京津冀一体化 10.80%、人民币贬值受益 11.09%、光伏 9.09%、共同富裕 11.23%、创投 9.69%、
医疗器械 10.75%、智能家居 10.74%、碳中和 10.07%、长三角 9.56%）。
用户对此的裁决：「雄安新区这种概念，完全是当初建设时炒的题材，以后几乎不可能复炒；
储能说白了就是电池行业，屏蔽了也不会影响从行业侧判断」。

### 三、改在哪

只改 `quant_terminal/concept_blocklist.txt`（**唯一入口，绝不改 `concept_map.csv`**）：

- 名单 40 → **67** 条，文件 1,659 → 3,041 B
- 新增「档4」分档，27 条，带完整注释（判据、数据源、复查方法）
- 档1 结构性标签 16 条 / 档2 僵尸旧题材 18 条 / 档3 大杂烩 6 条 / **档4 = 27 条**

读取层是 `engine.py:1115 load_concept_blocklist()`（按 mtime 失效缓存）+ `engine.py:1137 _strip_blocked_concepts()`（按 `|` 拆词、**全名精确匹配**，绝不子串）。
调用点覆盖 `engine.py` / `dragon.py` / `breakout.py` / `server.py` 共 6 处 ⇒ **改 txt 即全链路生效，无需重导 map、无需改任何 py、无需重启**。

### 四、效果与释放

- 终端可见概念 **390 → 324**（map 390 − 屏蔽 67，含交集）
- `ma_baseline.json` / `trend_data.json` 三个档位（4/5/6 线）快照已刷新为 324 条
  （刷法：`GET /api/concept_ma?lines=4&force=1`，约 33 秒，会自动滚动双槽 + 落盘）
- 竞价打板重跑一遍：结果行 23 条不变、参考票 6 只不变、**新结果行含屏蔽词 0 处**
- 归档零污染复检：`auction_latest.json` rows=23 / `verdict=ref` 0 行 / `info` 无 refs 键

**释放方法**：从 `concept_blocklist.txt` 删掉对应那一行即可（`os.utime` 或任意编辑器保存都行），
mtime 一变缓存自动失效，**不需要重启 8799**。67 条里 66 条仍在 `concept_map.csv` 里随时可放回；
唯一放不回的是 `2026一季报预增`（已从 map 消失，属财报期临时池，正常）。

---

## v2.376 — 2026-11-23

**竞价打板新增「一字板参考通道」**（用户 m00662 → m00721 → m00833 三轮定案）。

### 一、为什么必须旁路做

用户诉求：9:27 跑竞价打板时，把**除 ST 外所有开盘即涨停（一字板）**的票列出来当参考 ——
因为「某板块内出现一字板，同板块其他票如果也进了竞价打板，胜率可能更高」。

硬约束：这个模式正在攒回测数据，**参考名单绝不能改动现有选股结果**，
否则前后两个月选出的票条件不一致，回测就废了。

所以整条链路完全独立：
- 参考票**不进** `results` 数组 → 归档 `data_archive/scan/auction_*.json` 一行不少也一行不多
- 参考票**不进** `auction_info`（`save_scan(info=...)` 会把它一起写进归档）
- 只走独立键 `SCAN_STATE['auction_refs']` → `/api/scan/result` 的 `auction_refs` → 前端独立渲染

实测确认：跑完一轮扫描，归档 rows 仍是 23、`verdict=ref` 0 行、`info` 无 refs 键。

### 二、后端（`auction_scan.py` / `server.py`）

- `limit_up_pct()` 补北交所 **30%**（原来非主板一律返回 20%，920 段会被算错涨停价）
- `_tx_sym()` 补 `bj` 前缀（实测 `bj920001` / `bj430047` / `bj830799` 全通；
  原来 920 段被当成 `sh920001` 发出去，腾讯回 `v_pv_none_match` 空字符串）
- 新增 `_board_of()` / `_csv_name()` / `scan_refs()`：
  - 自己扫一遍 `kline_data/daily` 的**全部** CSV（`SH`/`SZ`/`BZ`），不复用主扫描的 `nums`
  - 判据是 `abs(今开 - zt_price(code, 昨收)) < 0.005`，不用「涨幅≥9.9%」这种模糊口径
  - 排除 ST / 退（`is_st()`），其余不设任何市值、价格、成交额门槛（用户明确要求「不设其他任何条件」）
  - 按竞价额降序，`REF_MAX=60` 兜底
- `scan()` 末尾把结果塞进 `res['refs'] / n_refs / ref_elapsed`（在 `res.update({...})` 之后、`return res` 之前）
- `server.py` 三处：扫描分支写 `SCAN_STATE['auction_refs']`（逐行补 `_attach_trend_status` 拿板块档位）、
  `/api/scan/result` 下发 `auction_refs`、`_cache_scan_slot` 槽体存一份给读缓存用
- **坑**：`/api/scan/cache` 返回的 `'slot'` 是个**白名单字典**，不在这里列出的键一律不下发 ——
  漏了 `auction_refs` 会导致「单击读上次结果」时参考块消失。已补。

### 三、前端（`terminal.html`）

参考快照：今日 6 只（中京电子/真视通/荣联科技/德龙汇能/联创电子/克来机电），耗时约 1 秒。

- **参考块在列表上方**：独立 `<div id="aur-ref-box">`，13 列对齐主表；`结论`列显示紫色「参考」
- **上限 10 只**，超出的点「▾ 展开全部」；底部「▴ 收起参考」折叠成一行摘要
- **不受沪/深/创/科 4 个筛选框限制**（m00833 明确要求），也不与主列表去重（m00721 ④ 允许重复）
- 行 id 用 `aur-row-N` 前缀 + `selectStock(code,-1)`，避免和主表 `row-N` 的选中态打架；
  首列不是 6 位代码文本，所以 `tierPulse()` / `tblAnim()` 会天然跳过参考行，不会被误标涨停
- **行业名 / 概念名做 3 秒呼吸**（趋势色 ↔ 紫）：
  - 用 **JS `setInterval` 改 inline style + CSS `transition`**，**不用 `@keyframes`** ——
    用户机器 Windows「显示动画控件和元素」是关闭的，CSS 动画会被整体抑制（v2.292b 踩过）
  - 收起参考块时呼吸**照常生效**（m00833 ⑤：不展开也要能看出哪些票有一字参考加成）
- **概念排序**（`conceptSegs`）：①概念内有（别的票）一字板 ②概念趋势好 ③其他。
  「含一字板」优先级最高，压过原来的趋势排序（m00721 ③）

### 四、修掉的一个语义 bug

第一版把「该概念里有票一字板」判成命中，结果 **167 个概念里 111 个（66.5%）全亮紫** ——
因为参考票本身也在主列表里（④ 允许重复），荣联科技自己 38 个概念全部自命中。

用户 m00662 原话是「同板块内的**其他票**」，语义是「别人是一字板 → 我受益」，自己给自己染色没意义。
改成命中集合记 `{名称: [代码...]}`、判定要求「存在一只不是自己的」之后，降到 70/167（41.9%），
且 6 只参考票的行业全部不再自亮。

残余的 41.9% 是数据本身的特征（今天 6 只一字板集中在 AI/电子，而「DeepSeek概念」「物联网」
「芯片概念」这类宽泛概念在主表 23 只里就有 6 只挂着），不是 bug。

### 五、附带的北交所修复

查北交所板块数据时发现：`industry_map.csv` / `concept_map.csv` **早就有北交所数据**
（`industry_map.csv` 357 行 `BZ*`、`concept_map.csv` 359 行 `BZ*`），
之前「北交所没有行业/概念」的判断是错的 —— 错在键格式：map 里是 8 字符 `BZ920001`，
而消费方用 6 位裸码 `.get()`。`engine.load_industry_concept_maps()` 已经做了剥前缀归一，
所以不用补数据、也不用改索引逻辑。

（用桌面导出的同花顺北交所数据对拍过：行业 118/118 全一致；概念仅 5 处命名变体
`AI PC`↔`AIPC`、`WiFi 6`↔`WiFi6`，不值得动 —— 改了会把同概念劈成两个板块。）

---
## v2.375 — 2026-11-23

**设置窗信息精简**（用户 m00462：「设置窗口越来越大了，做一些信息精简」）。

删掉的是**说明文字**（灰字讲解），功能、按钮、开关一个没动。共 10 处：

- 浮窗分时：复选框后「光标在原浮窗所在的左半屏 → …尺寸变化时可能翻面跳一下」的长解释
- 同花顺 fuyao：`fuyao_fetch.log` / `quote_cycle.log` 日志说明块
- 通达信 tdx-aidata：`TdxAiData.ini`「原样不动=不修改」说明块
- 本地调用审计账：括号解释（链接本身保留）
- 「⚠ 这个源不参与本地K线写入」块
- 「禁用源：东财 push2 / AKShare 个股+行业 API (被封…)」块
- 「🔒 行业/概念映射 (industry_map.csv / concept_map.csv)：只读 — 唯一入口=…」块
- AI 分析：主备互换按钮右侧的说明 span（**「⇅ 主备互换」按钮保留**）
- AI 分析：Key 回退链整块（环境变量 `AI_PRIMARY_KEY` / `AI_BACKUP_KEY` / `~/.modlens/config.json` / `******` 回显 / 「测试」走已保存配置）
- 打赏文案三行压两行，去掉重复的「这个终端…全部开源免费」

保留未动：**「⏸ 已暂停」条件警告**（`_tdx.enabled===false` 时才出现，属功能性状态提示，不是说明文字）。

设置窗整体高度 782px → 758px（打赏区块二维码顺手从 96px 收到 72px）。

---

## v2.374 — 2026-11-23

新增**打赏入口**（用户 m00001：「我把这个开源了，但是我想做个打赏功能，别人用的话可以给我扫码付款」）。
选微信赞赏码：收款免手续费、钱直达零钱、提现 0.1%。**完全自愿、不解锁任何功能。**

三处落地：

- **README 新增「九、支持这个项目」**（原「九、许可」顺延为「十、许可」）：赞赏码图 + 四条说明（金额随意 / 打赏不换取任何东西 / 纯自愿个人赠与 / Star 和 Issue 也算帮忙），末尾注明「个人业余作品，不开票、不签合同，MIT 下无附加条件」。
- **新建 `.github/FUNDING.yml`**：`custom:` 指到 README 该节，仓库页出现 Sponsor 按钮。不配 `github:` —— GitHub Sponsors 大陆个人无法提现。
- **终端 ⚙ 设置窗新增赞赏码区块**：插在「版本」框下方、「界面」框上方；点二维码弹出全屏放大层（`#dnt-win`，z-index 10080），ESC 或点遮罩空白处关闭（已登记进 `escHandler` 的关闭列表，后开先关）。

**二维码为什么内联进 `terminal.html`、而不是引用图片文件**：`server.py` 的 zip 升级 `keep` 列表只有 `.py/.html/.js/.vbs/.ico/.css`，`.png` 不会被升级带下去 —— 老用户点完「更新版本」图就 404。所以存 `var DNT_QR='data:image/png;base64,…'`（46,988 字符）。

图片处理：原赞赏码是 1296×1296 深底卡片，裁出白色二维码方块 607×606，四周补 28px 纯白静区（扫码需要），再 pal64 量化 —— 663×662、**35,240 B**。pal64 是安全下限：量化误差实测偏移>30/通道的像素占 0.00%，降到 pal32 会到 0.47%、二维码边缘开始糊。

同一份字节另存 `assets/support/wechat-donate.png`（sha256 一致）给 README 用。

---

## v2.373 — 2026-11-22

特色指标「沪深300头部/全流通市值」上图右侧指数刻度**末位被裁**（用户 m42709：「右侧的指数点位标尺是不是少了个0」—— 看起来 `6000` 变 `600`、`5500` 变 `550`）。

**不是数据少了 0，是文字被画布右边缘裁掉。** 取证：从 `chart.getZr().storage.getDisplayList()` 捞右侧 80px 内的 Text，量 `getBoundingRect() + applyTransform(getComputedTransform())` 的真实右边界 —— 7 个刻度内容全是 4 位、右边界**全是 1330.1**，画布宽 **1325**，超出 5.1px。

**真因**：上图 `grid.right` 只有 **24px**，而 `axisLabel` 4 位数字实测宽 **21.1px** + `margin` 8px = 29.1px，放不下。右轴是 v2.372 新加的，当时只想着把线塞进去、没给刻度留位置。ECharts 对这种超界**不报错、照画**，超出画布的部分就是看不见。

**修法**：上图 `grid.right` 24 → **56**（对齐 `idxpDrawPe` 的 58、`idxpDrawEb` 的 60）。**同一串 `grid: {left: 60, right: 24, …}` 在 c2（下图比值，无右轴）里也有一份**，那份保持 24 不动 —— 锚点必须写成「`idxpSt.c1 = echarts.init(box1);` + 下一行 setOption + grid」连着，只搜 grid 串会命中 2 次。

**验收**：c1 `gridRight=56`、7 个刻度 `badN=0`、截图右侧 `6000/5500/5000/4500/4000/3500/3000` 全部完整；c2 仍 `gridRight=24`、右侧无刻度；`_chk286.py` 24 blocks / failed=0。

> 通用判据：ECharts 轴标签超出容器**永远不会报错**，只会静默被裁。凡是「数字看着少一位」，先量 `getBoundingRect()` 右边界 vs `chart.getWidth()`，比怀疑数据快得多。

---

## v2.372 — 2026-11-22

特色指标三项修（用户 m42407）。

### ① 「沪深300头部/全流通市值」叠加沪深300收盘价
后端 `head_ratio_series()` 补 `close` 字段 —— 沪深300 每日收盘本来就在算 `fcap = c * k` 时取过，只是从没吐出来（缓存命中分支也要带，否则第二次点击曲线消失）。前端 `idxpDrawHead()` 上图加第二个 yAxis（左「亿元」右「指数」）+ 收盘价红线 `opacity 0.55`，tooltip 补一行。实测 1668 点，末值 4763.84 亿 / 3954.57 / 0.9876%。

### ② 两套勾选条同时挂出来（真 bug）
`idxpEbPaintTabs()` 只清 `#idxp-eb-tabs`、`idxpPePaintTabs()` 只清 `#idxp-pe-tabs`，互不知道对方存在；从市盈率切到股债利差时，pe 那排上一轮画的还带着 `display:flex` ⇒ 两组并排。抽 `idxpTabSync()`，两个 PaintTabs 开头都先调，按 `idxpSt.cur` 统一决定谁显示、其余藏掉并清空。

### ③ 股债利差 2 秒 → 63ms
CLI 直调 `series` 197ms / `overview` 447ms，HTTP 却是 2.0s；换解释器（3.12.10 / 3.12.14）排除环境后，cProfile 定位 94% tottime 在 `series()` 自身。两重真因：

- `series()` 对 5248 个点各做一次「从 i 往回线性比较」的窗口回扫，ma=30 平均每点 610 次 ⇒ 约 320 万次纯 Python 比较；改 `bisect_left(objs, thr, 0, i+1)`（objs 已升序）⇒ ma30 200.9→**13.9ms**、ma60 405.5→**11.8ms**，5248 点 `avg/up/lo` 逐点差 <1e-12，与乐咕末行 `0.061726/0.072172/0.051280` 仍逐位一致。
- 一次 HTTP 请求要算 4 遍全量序列（`series` 1 遍 + `overview()` 里 3 遍，而 `limit=1` 也是先全算再切尾）；加进程级 `_SER_CACHE`（签名 = 四张源表 csv 的 `mtime_ns:size`，缓存存全量、`_slice_out()` 返回时切尾）⇒ `limit=1` 200ms→**0ms**，`overview` 447→37ms；`sync()` 末尾 `clear_cache()`。

实测 HTTP：`/api/idx_eb?code=000300&formula=pe&ma=30` **2.04s → 63ms（509 KB）**、`ma=60&limit=1` **2.7s → 16ms**、`mode=meta` **1.35s → 9ms**；切换 2.5年/3年/PE/股息TTM 实测 **155/180/170/195ms**；关窗重开首帧 **50ms**。

---

## v2.371b — 2026-11-22

### 新功能：重要新闻浮窗折叠（默认只显一张，点按钮向上展开）

需求原话：「现在超过一个浮窗会向上堆叠，改成在第一个弹窗上沿做一个向上展开更多的按钮，一个弹窗正常显示，有更多则需要点击展开」。

- **结构改成两层**：原来 `#news-toast` 自己就是卡片列表（靠 `column-reverse` + `appendChild` 让新卡堆最上面）。现在外层只装两块 ——
  上 `#nto-more`（展开条）、下 `#nto-list{flex-direction:column-reverse}`（卡片）。折叠只有一条规则：
  `#news-toast.nto-fold #nto-list .nto:not(.nto-top){display:none}`。
- **`ntoFoldApply()`** 在每次增删后重算：**DOM 末尾 = 视觉最上 = 最新**打 `.nto-top`；`extra = n-1`，
  `>0` 显按钮（`▲ 还有 N 条` / 展开后 `▼ 收起 N 条`），`≤0` 藏按钮并复位折叠态；
  外层 `.nto-fold` 跟着开合；容器 `display:none` 当且仅当一张卡都没有。
- 按钮监听**在函数内一次性绑定**（`more._ntoBound` 防重），**不用内联 onclick** —— 那段代码的作用域不保证是全局。

### 修复：一次灌多张后按钮数字不归位

- **现象**：一次灌 12 张 → 按钮显示「▲ 还有 11 条」，170ms 后 4 张淡出删掉、列表只剩 8 张，**数字却停在 11**。
- **真因**：`ntoPush` 末尾调 `ntoFoldApply()` 时那 4 张还带 `.out` 没真删（`children.length` 仍算它们）；
  而淘汰用的 `setTimeout(…,170)` 回调里只 `removeChild`、没有重算 ⇒ 回调里补一句 `ntoFoldApply()`。

### 验收（Playwright 1707×1065，真实鼠标点击）

- 折叠态灌 5 张：`#news-toast` 子元素 **2**（按钮 + 列表，隔离成功）、列表 5 张、**可见 1 张**、按钮「▲ 还有 4 条」
- 点开：可见 **5 张**，`boxRect.y 946 → 668`、`h 85 → 363`，而 **bottom 恒定 1031.68** —— 底边钉住、向上长高
- 右键删最上面那张：新卡自动接 `.nto-top`、数字 4→3；删到只剩 1 张按钮自动消失；删光容器隐藏
- 灌 12 张 600ms 后：列表 **8 张**、按钮「▲ 还有 7 条」（数字归位）；展开态来新卡保持展开且新卡在最上
- 缩到 1500×900：仍贴 `#news-tick-l`（左/宽/底差全 0）

只改前端，**F5 刷新即可，不用重启服务**。

## v2.367f — 2026-11-22

### 修复：`/api/idx_head` 在东财日K 端点不可达时整条指标失效

- **现象**：特色指标第 4 项「沪深300头部/全流通市值」显示「指标暂不可用（取不到 ETF 或沪深300 数据）」，
  而此时 `push2.eastmoney.com/api/qt/stock/get`（快照 `f84/f117`）仍 200 正常。
- **真因链**：`etf_src.head_ratio_series()` 里 `E.read_index_daily(code)` 传的是**六位** `'510300'`，
  而本地存档文件名是 `SH510300.csv` ⇒ 恒 0 根 ⇒ 立刻落到联网 `full_bars()` ⇒ 东财 kline 一挂就 `None`
  ⇒ `None.get()` 抛异常 ⇒ 被 `/api/idx_head` 的 `except` 吞成一句文案。**「本地存档 + 每日增量」的定位被自己绕过了。**
- **三层修**：
  1. `rows = E.read_index_daily(norm_code(code)) or []`，只有 `len(rows) < 30` 才联网补数，且补数失败只打 stderr 不致命；
  2. 新增 `_tencent_bars(code, max_pages=6, page=640)` —— 腾讯 `_fqkline_req` 对 ETF 字段完全同构，
     带 `end=` 往前翻页；实测单页硬上限 **640 根**，2020-01-02 起只需 3 页；
  3. 🔴 `full_bars()` 开头 `if not raw: return None` 让末尾的 `return _tencent_bars(code)` 成为**死代码**
     （v2.367e 加了兜底仍 0 根就是这个原因），改成 `kl = []; if raw: …` 一路落到兜底。
- **验收**：`/api/idx_head` 冷 3743ms → 热 **45 / 7 ms**；`/api/idx_list?limit=60` 164ms；`/api/idx_pairs` 2ms；
  浏览器第 4 项双图各 1668 点、末值 `4763.84 亿 / 0.9876%`、`idxp-msg` 为空。

### 注意

- `version._VER_MARK` 会把源码注释里的 `v2.367d:` 之类当成版本号 ⇒ 发版时 `VERSION` 必须跟到代码里的最大标记 **v2.367f**。

## v2.370 — 2026-11-22

### 特色指标新增第 6 项「市盈率走势图」（v2.370c / v2.370d）

照乐咕 `legulegu.com/stockdata/hs300-ttm-lyr` 复刻：六条线（等权滚动PE / 滚动PE / 滚动PE中位数 / 各自静态三条）＋ 指数红线副轴 ＋ 百分位模式 ＋ 缩放条，覆盖 11 只宽基。

**三条线口径（与乐咕 2026-11-20 逐位对拍）**

| 乐咕字段 | 公式 | 自算 | 乐咕 |
|---|---|---|---|
| `addTtmPe` 滚动PE | `Σ总市值 ÷ Σ(总市值/PE_TTM)`，只算 PE>0 | 12.739 | 12.74 |
| `ttmPe` 等权滚动PE | `mean(PE_TTM)` 且 **`0<PE<=300`** | 28.181 | 28.18 |
| `middleTtmPe` 中位数 | `median(PE_TTM)`，只算 PE>0 | 17.758 | 17.78 |

「等权」那一档最费劲：全样本简单平均 35.15（高 6.97），调和 15.05、几何 19.99、市值加权全不对；乐咕做**截尾**，当天剔掉洋河 850.88 / 华大九天 633.41 / 中国卫星 515.86 ⇒ 28.18。「剔最高 3 只」在多日期复核偏差随年份变大（2025-06-30 自算 31.38 vs 乐咕 29.72），**`PE<=300` 截断更稳**，采用它。

**三源阶梯**（`_pick_src` 顺序 `lg_month > csi > day`，前端副标题照实标「源」）

- 乐咕 `api/stockdata/index-basic-pe`（2005 起月/周）：`token = md5(今天)`，**必须先 GET 首页拿 cookie 再带 `Referer` + `X-Requested-With`，否则 401**；免费档只有 `000300.SH`，`freq=day` 静默退化成 month
- 中证 `csindex-home/perf/index-perf` 的 **`peg` 就是滚动 PE TTM**（2013 起；**深市 399 开头一律 rows=0**）
- 东财自算：`RPT_INDEX_CONSTITUENT`（成分）+ `RPT_VALUEANALYSIS_DET`（全市场 PE/市值，12 页 5,580 只），**只能回溯到 2018-01-02**，但任何指数都能算

**130 倍提速**：原 `backfill(code)` 每只指数各拉一遍全市场估值表 ⇒ 11 只 × 2047 天 × 12 页 = 27 万请求 ≈ 3.3 小时。新增 `backfill_all()` 改成「**日期外层、多指数共用一份 `fetch_vals()`**」⇒ **2,047 请求 / 6.5 分钟**。并发实测 3→0.194s/天、16→0.103s/天，24/32/48 不再变快 ⇒ 上游限速 ~0.17s/天，**加并发无用、改结构才有用**。

**修掉的三个前端真 bug**

1. `idxpPeSt.on` 里没有 `peg` 键 ⇒ 中证单线源（科创50 / 红利指数）**nSeries=1，只有指数线、一条 PE 都没有**
2. **活锁**：`idxPairLoadPe()` 原用 `while(true)` + `seq` 自增丢过期帧，但每次 `continue` 又把 seq 顶高一次 ⇒ 几颗胶囊几乎同时点下时多个循环互相追杀、永不收工（图停在旧版）。改「**单飞 + 只要最新 `want`**」后 4 秒内收敛
3. `idxpPeSt.ov` 声明了 `ov: null` 但**从没赋值** ⇒ 左列 11 项小字永远「点击加载」，补 `idxpPeLoadOv()`

**能力矩阵**：沪深300 / 上证50 `2005 起 · 乐咕月频`；中证500 / 中证1000 / 上证综指 / 红利指数 / 中证红利 / 中证全指 `2013 起 · 中证官方`；科创50 `2020-07-06 起 · 中证官方`；深证成指 / 创业板指 `2018-01-02 起 · 自算(东财)`。**沪深300(非金融) 放弃**（东财估值表只到 2018，做不了全历史）。

新增 `quant_terminal/pe_ratio.py`（40,253 B / 975 行）；`server.py` 加 `/api/pe_ratio`（`code` / `src` / `limit` + `mode=meta|overview|sync`，成功落存档 `pe_ratio`）；`archive.py` 的 `_WIN_NAMES` 补 `pe_ratio`；`terminal.html` 加左列第 6 段 + 勾选胶囊 + 百分位模式 + 存档秒显。

v2.370d 再修一处：`idxpPeSt.ov` 声明了但**从没赋值**，左列 11 项小字永远「点击加载」—— 补 `idxpPeLoadOv()` 拉 `/api/pe_ratio?mode=overview`（43 ms）后小字变成「从 2005-04-29 · 乐咕月频」。

---

## v2.369 — 2026-11-22

### 特色指标 · 第 5 项「股债利差」（照 legulegu 复刻）

数据层新建 `quant_terminal/equity_bond.py`（753 行），本地存档在 `kline_data/equity_bond/`。

- **三个数据源**
  - **乐咕** `GET /api/stockdata/equity-bond-spread?code=000300.SH&token=md5(YYYY-MM-DD)`
    - 必须**先 GET 页面拿 cookie**（acw_tc / LAAA / JSESSIONID）再带 `Referer` + `X-Requested-With`，否则 401
    - 免费档**只开沪深300**：`5248` 行 / `2005-04-08` 起，三套公式（peSpread / dvSpread / dvTtmSpread）全有
    - `000300.LG` / `000016.SH` / `000905.SH` / 去点号 / 小写 `.lg` / `&vip=1` / 5 种 token 变体 ⇒ 全返 71 B 的 `{"vip":false,…}` 或 401
  - **中证** `csindex-home/perf/index-perf` 的 **`peg` 字段就是 PE TTM**（2013 起，三档都有）
  - **东财** `RPTA_WEB_TREASURYYIELD` 的 **`EMM00166466` = 中国 10 年期国债收益率**（回溯 1990 年）

- **指标口径**
  - `股债利差 = 1 / 指数加权滚动市盈率TTM − 10年期国债收益率(%) / 100`（小数，0.063 = 6.3 个百分点）
  - **通道 = 「往前推 N 个月、同月同日」的闭区间扩张窗口**（不是交易日窗口！）
    - 等价 `date(y, m, min(d.day, 该月天数))`，起点 = 数据首日（首日之前无历史）
    - 反证：固定 610/609/611 交易日命中率全 ≤ 20.5%；取该月月末 99.104%；按日回退 98.361%；开区间 49.96%；W=29/31 约 11%
    - **只有 W=30（2.5年）同月同日闭区间 = 100.000%**（avg 与 sd 各 5248/5248，最大残差 5.00e-07）
  - 标准差 = **总体标准差**（除 n，不是 n-1）；比对容差必须 **5e-7**（乐咕只给 6 位小数）
  - 三套公式：`pe`（1/市盈率）/ `dvttm`（等权股息率TTM）/ `dv`（静态股息率）；后两者 `利差 = 国债收益率 − 股息率`，**方向相反**、量纲是百分点

- **能力边界（实测，不猜）**
  | 标的 | 公式 | 起止 | 源 |
  |---|---|---|---|
  | 沪深300 | pe / dvttm / dv | 5248 行 · 2005-04-08 起 | `legulegu` |
  | 上证50 | pe | 3376 行 · 2013 起 | `csi+treasury` |
  | 中证500 | pe | 3376 行 · 2013 起 | `csi+treasury` |
  - **沪深300(非金融)放弃**：东财 `RPT_VALUEANALYSIS_DET` 只能回溯到 `2018-01-02`（2014~2017 全空），`RPT_INDEX_CONSTITUENT` 虽 2010 年就能查但估值补不上
  - **其它指数的股息率放弃**：东财 `RPT_INDEX_DIVIDEND` / `RPT_INDEX_TS_DIVIDEND` / `RPT_VALUE_INDEX_DIV` 全 `报表配置不存在`(9501)；中证 `index-perf` 只有 17 个字段
  - 口径差异：乐咕用「成分股 Σ总市值 ÷ Σ(总市值/PE_TTM)、剔 PE≤0」算 PE（沪深300 = **12.739**），中证 `peg` 是官方加权 **13.09** ⇒ 利差差约 **0.002 个百分点**，是数据源差异不是 bug，副标题标 `源 csi+treasury`

### 后端
- 新增 `GET /api/idx_eb`：`code=000300|000016|000905`、`formula=pe|dvttm|dv`、`ma=30|36|60`、`limit=N`，另支持 `mode=meta`（只回元信息 + overview）与 `mode=sync`（重拉三家源表）
- 成功结果落存档 `idx_eb`（`data_archive/window/`）；`archive._WIN_NAMES` 加该名字
- `_pw_idx()` 预热末尾补 `_eb.snapshot_today()`：周末 `skip-weekend`、工作日 `<1506` `skip-intraday`

### 前端
- 「特色指标」左列新增分隔线 + 「股债利差」小标题 + 三档标的（各带「2005 起 · 三套公式」小字）
- 选中后**单图五线双轴**（第二张图折叠让位）：`股债利差` 蓝 + `指数收盘` 红右轴 + `均线(N年)` 橙 + `+2σ` 绿 + `-2σ` 紫；`dataZoom` = inside + slider
- 标题栏挂三组按钮：公式三档 / 均线三档（2.5年·3年·5年）/ 「同步」；不支持的公式按钮置灰（`opacity .45`）并给出说明
- 存档秒显：`idxpEbArchiveFirst()` 先读 `/api/snapshot?name=idx_eb` 立刻画，再拉真数据覆盖（实测 **110 ms**）
- 浅/深主题两套色；canvas 随容器宽度自适应（1325 → 1463 → 1325 实测）

### 修掉的 4 个真 bug
1. **切标的没收敛公式** —— 沪深300 选了「等权股息率TTM」再切上证50，前端仍拿 `dvttm` 请求，后端回「不支持」，界面卡在上一档的图，看着像「点了没反应」。修法：`idxpEbFitFormula()` 先收敛到该档支持的集合
2. **快速连点丢最后一帧** —— 真因是 finally 里拿「当前 UI 口径」和 `want`（最后一次设的值）比，两者**不可能相等** ⇒ 永远不补最后一帧。改成 `while(true)` + `seq` 自增，期间又点就整帧丢弃重拉
3. **「同步」提示被覆盖** —— 先写「同步完成 Ns」再 `await` 重画，后者又写「计算中…」再清空。顺序必须反过来：先 `await` 重画，再写结果
4. **`idxpSetTwoPane(false)` 必须在 `echarts.init` 之前折叠第二张图** —— 否则 0 尺寸容器让控制台刷 `Can't get dom width or height`

---

## v2.368 — 2026-11-22

**特色指标 / 指数一览「先读存档秒显，再拉最新」**

用户反馈：首次打开「特色指标 → 沪深300头部/全流通市值」等了很多秒。查下来**存档一直都在**
（`data_archive/window/idx_head.json` 63 KB，`GET /api/snapshot?name=idx_head` 只要 40 ms），
但前端 `idxPairEnter()` / `idxListEnter()` **从来没有读存档这条路**，一律直打 `/api/idx_head`
（冷启实测 27.2 秒）与 `/api/idx_list`（冷 1.9 秒）—— 冷启时预热线程正在算同一条序列，两边抢网络。

改法照抄已经用了两轮的范式（v2.323 五窗落盘、v2.325 三趋势线）：**先 `/api/snapshot` 立刻画，
再拉真数据覆盖**。

- 新增 `idxPairArchiveFirst()`：按 `idxpSt.cur === IDXP_HEAD_LBL` 选 `idx_head` / `idx_pair` 两份存档
- 新增 `idxListArchiveFirst()`：`idxlSt.rows = payload.rows` + 恢复 `idxlSaved()` 选中 + `idxlPaintList()`
- `idxPairEnter()` / `idxListEnter()` 各插一步「读存档」
- `idxPairLoadHead()` / `idxPairLoad()` / `idxListLoad()` 的「加载中…」加 `if(!c1)` / `if(!rows.length)`
  守卫 —— 否则会把更具体的「存档 02:13 · 正在拉最新…」提示盖掉

**验收**：用 `page.route` 把两个计算接口各拦 8 秒模拟冷算 —— 特色指标首帧 **103~112 ms**、
指数一览 **35 ms**（17 行），画上屏时提示已是「存档…· 正在拉最新…」，真数据回来自动收掉；
控制台 0 error / 0 warning。

---

## v2.367 — 2026-11-22

### 新增：5 只沪深300ETF 进「指数一览」+ 特色指标「沪深300头部/全流通市值」

- **`quant_terminal/etf_src.py`（新建）** —— 5 只沪深300ETF 的取数与指标，走东财通道：
  - `ETFS` = 510300/510310/510330/159919/515330，前端短名 `300华泰/300易方/300华夏/300嘉实/300天弘`
  - 日K `push2his.eastmoney.com/api/qt/stock/kline/get?secid=…&beg=20200102`，**历史从 2020-01-02 起**，5 只各 1668 根，本地存档 + 每日增量
  - 规模/份额：季报 `fundf10.eastmoney.com/FundArchivesDatas.aspx?type=gmbd`（必带 Referer）+ 实时 `push2.eastmoney.com/api/qt/stock/get` 的 `f84`/`f117`
  - 指标 = 5 只 ETF 规模合计 ÷ 沪深300 流通市值（`secid=1.000300` 的 `f117`），末值 **4763.84 亿 / 0.9876%**
- **接入**：`idx_registry.ALL` +5 条（`src:'em'`）与 `ETF_CODES`；`engine` 三处的 `src_of=='em'` 分流；`idx_store.ensure/sync/deepen` 同样分流；`server` 新增 `/api/idx_head`，预热里跑 `snapshot_today()` 与 `head_ratio_series()`
- **前端**：「指数一览」左列 17 只（末 5 只 ETF 带 点数/涨跌幅/趋势词）；「特色指标」第 4 项双图（上=头部规模亿元青绿单线、下=占比 % 金线带淡金面积）

### 修掉六个静默错误

1. `_secid('510300')` 返回 `''` —— 只认带前缀写法 ⇒ 补 `norm_code()` 同时认 `510300`/`sh510300`/`1.510300`
2. `fcap=0` 时 ratio 归零 ⇒ 加 `_K_LIVE` 实时兜底
3. **`gmbd` 数字带千位逗号**（`'1,068.79'`）⇒ `float()` 抛 `ValueError` 被 skip，**上亿的季全丢**（指标算出 0.4051% 而真值 0.9876%）
4. **份额不能只做前向填充** —— 510300 季报 2026-09-30 = 241.20 亿份，实时 `f84` = 515.41 亿份，一个半月真的翻倍；改「季报点 + 每日真值快照点拼时间轴 → 线性插值」，否则 2026-10~11 段差 2.2 倍
5. 快照 `share` 单位差 **1e8**（`f84` 是「份」、`gmbd` 是「亿份」）⇒ 曾算出 `ratio = 95,032,774%`
6. 快照日期必须取**最后一根日K的日期**（众数）—— 按 `today` 记会把周五收盘记成周六，时间轴多假点、周五永远缺真值
7. `ETFS` 里 code 是六位而本地库文件名是 `sh510300.csv` ⇒ 读库一律过 `norm_code()`（否则 `read_index_daily` 恒 0 根）

### 性能

- `head_ratio_series` 原每次 4.7 秒（`gmbd×5` 0.74 + `snap×5` 0.60 + `_interp` 里 1668×5 次 `strptime` 0.4）
- `_interp` 加**序数快路径**（`isinstance(x,int)` 直接用）+ `_HEAD_CACHE`（key = 日K/沪深300/ratio json 的 `mtime:size`，TTL 600s）
- 冷 4.67s / **热 0ms**；`/api/idx_head` 3.6~4.6s → **110~360ms**
- ⚠ **预热必须排在 `snapshot_today()` 之后** —— 快照写盘会改 ratio json 的 mtime，先算等于白算

## v2.366 — 2026-11-21

### 修「长历史被短源覆盖」+ 指数一览取全量历史

**一、前端只问 120 根（用户反馈「指数一览只到 2026-05-28」）**
- `idxlLoadK` 写死 `&limit=120` —— 120 个交易日正好回到 2026-05-28；`idxlDrawK` 的 `dataZoom` 还写死 `start: 40`。
- 改为不带 limit（走全量接口）；`bars = d.bars || d.ohlc || []`（全量回 `ohlc`、limit 回 `bars`，元素顺序都是 `[o,c,l,h]`）；
  `dataZoom.start = (bars.length > 120 ? 100 - 12000 / bars.length : 0)`（默认看最后 120 根，可拖到最左看全部）。
- 🔴 全量指数接口**不带 `ok` 键**（只有 `limit=` 那条带）⇒ 成功判据写 `!d.ok` 会把全量当失败、图上全白。

**二、长历史被短源覆盖（真事故）**
- 触发：`/api/kline?code=sh000922&limit=6000` → `ensure_index_daily(need=6000)` → `_fetch_index_full()`，
  而腾讯单次硬上限 2000 根 ⇒ `write_index_daily()` 整份覆盖 ⇒ `SH000922` 5314 → 2000 行（同批 `SH000300` 2049 → 2000）。
- 三层修法（`engine.py`）：
  1. `ensure_index_daily()` 加「不缩水」保护：`if cur and len(rows) < len(cur): return True`（拒绝覆盖，且返回 True 别让调用方重试）
  2. 新增 `_fetch_index_paged(code, max_pages=8, page=2000)`，用 `end=` 往前翻页拼满，tencent 分支改走它
  3. `get_index_bars()` 的 `_need = min(int(need or 0), 6000)` 夹上限
- 回归：撞前 5314 行 → 打 `limit=6000` → 撞后仍 5314 = PASS。

**三、12 只指数补到各自最深**
`sh000001` 2049→8758（1990-12-19）/ `sz399001` 2049→8722（1991-04-03）/ `sz399905` 2049→5314 /
`sh000300` 2000→5314 / `sh000922` 2000→5314 / `sh000016` 5557（2004-01-02）/ `sh000852` 5314 / `sh000985` 5314 /
`sz399006` 3999（2010-06-01）/ `883957` 2067（2018-05-17）/ `sh000680` `sh000688` 1669（源只到上市日）。

**教训**：任何「全量重取再整份写盘」的路径都必须先比长度 —— 短源（腾讯 2000 / 新浪 1500）会静默吃掉长库。

## v2.363 — 2026-11-21

**指数一览改版：左列 12 只 + 右上日K / 右下分时**（用户反馈：原来的七线叠图不是想要的）

### 改了什么

`市场总览` → `指数一览` 页整块重做：

| 项 | 改动前 | 改动后 |
|---|---|---|
| 布局 | 一条七线叠图 + 七张卡 | **左列 168px 纵向列表 + 右上日K(55%) + 右下分时(45%)** |
| 指数数 | 7 | **12**（七大 + 同花顺全A / 中证1000 / 中证全指 / 上证50 / 中证红利） |
| 顶栏右键候选 | 6 项 | **7 项**（沪深300 与中证500 两格都加 `sh000922`） |
| 记忆 | 无 | `localStorage['qt_idxlist_v1']` 记住上次选中 |

- `idx_registry.py`：`SLOTS` 两格候选各加 `'sh000922'`；`LIST_CODES` 扩到 12 只。
- `idx_store.py`：`IDX_INFO` 用 `setdefault` 补四个显示名；`LIST_CODES` 同 12 只同序。
- 日K **MA5/10/20 前端自算**（`/api/kline` 不带 `limit` 时 `mas` 是空 dict、`atr20` 为 null）；分时双 y 轴 + 0 轴/现价两条 markLine + 「开高低现」四项角标。

### 修了什么

1. **快速连点会被慢响应盖掉** —— `idxlLoadK`/`idxlLoadM` 的 `await` 回来后加 `if(idxlSt.cur !== code) return;`。**界面不报错、只是图不对**，只能靠切换复现。
2. **删了函数但导出还在** —— `window.idxListSetRange = idxListSetRange;` 残留 ⇒ 页面加载即 `ReferenceError`（只在控制台）。**以后删函数必须搜一遍 `window.xxx = xxx`。**
3. **分时 y 轴刻度印出 16 位浮点** —— 左轴顶端 `1,568.3025599999999`（溢出画布）、底端 `1,482.10644`；右轴 `+0.38%` 被顶出 grid。根因是 `scale:true` + 浮点 `min/max` 且 `axisLabel` 无 formatter。修法：`min/max` 先 `Math.round(*100)/100`、给 `interval`、两轴 `scale:false`、左轴 `formatter:(+v).toFixed(2)`；`grid.top` 10→12、`bottom` 20→22。
4. **改 DOM/JS 切片不要手拼分隔线的 `\u2550` 个数** —— 差一个字符就 `find()` 恒 −1。改用 `"var IDXL_COLS = ['#f0c040'"` 作地标再 `rfind('/* ')`。

### 验收

Playwright 1707×1065 真实点击：12 项左列全出｜日K 1325×514 在分时 1325×420 之上｜点第 8 项 → `candlestick 120 + MA5/MA10/MA20 + bar` + `line 242`｜连点 0→7→11 最终 `cur=sh000922`（竞态守住）｜`reload()` 后记忆仍在｜右键沪深300 → 七项、每项四段（名/现价/涨跌幅/趋势）｜浅色主题两图正常｜控制台 0 error。

刻度修后实测：`1482.11 / 1499.35 / 1516.59 / 1533.83 / 1551.07 / 1568.30` 全部两位小数，`over=0 / floatTail=0`。

## v2.362 — 2026-11-21

**顶栏指数栏右键菜单三处修**（用户反馈：右键第 6 格选上证50，结果第 7 格变了）

### 修了什么

1. **错位一格（真 bug）**：`renderIndices()` 里 `slot` 是**按 code 反查** `INDEX_SLOTS`，查不到才退回位置；
   而 `order[i]=slotCodeOf(INDEX_TOP7[i])` 是按**位置**生成的，`items` 里还可能缺项（`if(!v)continue`）⇒
   下标 `i` 与槽位错开 ⇒ 第 7 格报成第 6 格的 slot。**改成按位置取 `INDEX_TOP7[i]`**。
2. **前五格不再有右键**：`_ctx` 判据收窄到 `sh000300` / `sz399905` 两格 —— 前五格是最常用指数，不该能换。
3. **菜单显示四段信息**：每项一行 = 名称 / 现价 / 涨跌幅（涨红跌绿）/ 趋势描述词；
   数据取 `window._lastSentiment`（`renderIndices` 每轮已缓存）**零额外请求**；宽度 118 → 300px。
   同时**删掉**「替换「X」这一格」那行说明。
4. **右键先收悬停浮窗**：`#tv-tip` 的 `z-index:99999` 高于菜单的 10120，鼠标停在格子上浮窗会先弹出把菜单整片盖住；
   在 `idxMenuOpen()` 开头 `hideTvTip()` + `miniHide()`。

### 备注
- 只改 `quant_terminal/terminal.html`，无需重启服务。
- `terminal.html` 1,359,286 B / 22,370 行 / CR 0 / sha1 前 8 位 `01482675`。

---

## v2.361b — 2026-11-21

修「同花顺全A（883957）几乎全是绿K线」。

**现象**：顶栏切到同花顺全A 后打开日K，2067 根里 1969 根是阴线（绿占比 95.3%），
而同一天的创业板指只有 48.4%，明显不对。

**根因**：同花顺 10jqka 的日K接口把每天压成 4 个整数，需要按 `priceFactor` 还原成 OHLC。
原来的解法是「p0 = 收盘价、p1/p2/p3 是相对收盘的偏移」，**方向错了** ——
p0 其实是**最低价**，三个偏移分别是「开−低 / 高−低 / 收−低」。

**怎么查出来的**（两次才对，第一次也错）：
1. 先只验 OHLC 不变式（`low <= min(o,c) <= max(o,c) <= high`）枚举 6 种排列 ——
   能筛掉 4 种，剩 2 种都 100% 通过，**光靠不变式区分不了**。
2. 拿单日分时四价对拍 2026-11-20 —— 那天收盘恰好等于最低价（p3=0），
   多种映射算出同样四价，**没有分辨力**，据此改的第一版仍然 93% 全绿。
3. 真正定案靠两条独立证据：
   - **跨日昨收连续**：分时接口给 11-20 的昨收 `pre = 1562.358`，
     11-19 那天 `p0 + p3 = 1555.858 + 6.5 = 1562.358` 逐位吻合；按 `p0=收盘` 就对不上。
   - **偏移恒非负**：p1/p2/p3 三列全量最小值都是 0、从无负数
     （只有全部相对「最低价」才有这个性质；相对收盘则「开−收」必然出现负数）。

**修复**：`quant_terminal/ths_index.py` 的 `full_bars()` 解码改为
`lo=p0/pf`、`o=(p0+p1)/pf`、`h=(p0+p2)/pf`、`c=(p0+p3)/pf`；
**同时重建本地 CSV**（只改解码器没用，存进去的还是旧错数据）。

**结果**：2067 根 红 1166 / 绿 901 / 平 0 ⇒ **绿占比 43.6%**，OHLC 非法 0 根。
末两根：`11-19 O1597.875 C1562.358 H1597.875 L1555.858`、`11-20 O1532.32 C1488.051 H1542.296 L1488.051`。
浏览器实测 candlestick 红绿恢复正常。

> 版本号补成 `v2.361b`：代码里已带 `v2.361b` 标记（`current()` 取 `max(VERSION, 代码最大标记)`），
> VERSION 只写 `v2.361` 会让设置窗口永远显示「本地比远端还新」。

**顺带记两条坑**：
- 指数的全量 K 线接口字段是 `ohlc`（顺序 `[open, close, low, high]`），
  只有带 `limit=` 时才返回 `bars` —— 数红绿时别搞错下标
  （用 `d[1]`/`d[2]` 比了 low 和 high，得出「全绿」的假结论）。
- 本地 CSV 用文件名 `883957.csv`（无交易所前缀），因为同花顺全A 是自编指数。

---

## v2.360 — 2026-11-21

### 顶栏指数可替换 + 同花顺全A 全链路

**新增两个模块**

- `quant_terminal/idx_registry.py` —— 全仓唯一一份指数表。`ALL`（12 只）、`TOP7`（顶栏七格）、`SLOTS`（两格各自六项候选）、
  `BAR_CODES`。把原先散落在 前端 3 处 + 后端 6 处的七码硬编码全部收口到这一处：`engine.INDEX_DAILY_CODES`、
  `MarketSentiment.INDEX_MAP`、`server.INDEX_CODES` / `INDEX_NAMES` 现在都从它派生。
- `quant_terminal/ths_index.py` —— 同花顺网页通道（**同花顺全A 唯一的日K/分时来源**）。

**功能**

- 顶栏「沪深300」「中证500」这两格可以**右键**弹出候选菜单（同花顺全A / 中证1000 / 中证全指 / 上证50 + 两格互备），
  左键选中后**原位替换**；再右键新指数可以切回。选择写 `localStorage['qt_idx_slot_v1']` 记住。
- 换上的指数与原有七只**同等待遇**：进实时快照（`/api/sentiment` 的 `indices`）、进盘后存档、有悬停近5日浮窗、
  有分时、有日K、能点开中栏 K 线。
- 新增 `GET /api/idx_slots`（两格候选 + 12 只短名）。

**数据源事实（写进两模块 docstring）**

- 同花顺全A（883957）是**等权指数**。250 个交易日累计 −22.27%，按等权复算 −22.34%，按流通市值加权 −1.39%。
- 日K 只有 **2067 根 / 2018-05-17 起**（腾讯、新浪都没有这个指数）。
- 10jqka 日K：顶层平铺 dict；`price` 每 4 个数一天（`收盘 / 最高−收盘 / 最低−收盘 / 开盘−收盘`）；
  `dates` 只有 `MMDD`，年份靠 `sortYear` 累加还原；**`volumn` 单位是股，必须 ÷100 转手**才对得上腾讯口径。
- 10jqka 分时：顶层是**嵌套** `{'48_883957': {...}}`；`data` 是 `时刻,价格,成交额,均价,成交量` 分号分段；
  **顶层 `open` 恒为 0，开盘价要取第一点**。

**修复**

- `mtxResolve` 的裸 6 位分支只查 `sh`/`sz` 前缀，而 883957 是无前缀自编指数 ⇒ 被当成个股。
- 把登记表并进多股同列两张表写在 IIFE 里**等于没并**（`/api/idx_slots` 晚几百毫秒才回来）⇒
  抽 `mtxAbsorbIdx()` 并在 fetch 回调里再调一次。
- `self._json()` 之后漏 `return`：它不终止控制流，会拼出两段 JSON，HTTP 头早已发出，
  只在客户端报 `Extra data`。**以后 `self._json()` 后一律显式 return。**

---

## v2.359 特色指标 / 指数一览 — 2026-11-21

### 市场总览顶部从三页变五页

新增「特色指标」「指数一览」两页，与「市场总览 / 市场环境 / 情绪周期」并列。
`MKT_TAB_DEF` 扩成五页，`MKT_TAB_LBL` 补中文名；**`mktSetPage()` 的白名单必须同步扩**
—— 漏一个会被静默打回市场总览（本版踩过）。

### 特色指标：三组「指数 / 中证红利」双图

- 左列三组：创业板指/中证红利、科创综指/中证红利、科创50/中证红利（每项下标出「从 YYYY-MM-DD」）
- 上方：两条收盘价单线（**分子绿、分母红**），**双 y 轴** —— 两边量级差太大
  （2212 vs 5529），归一化会看不出真实点位
- 下方：两个指数的比值走势，金线 + 淡金色面积
- **历史起点取短板**：`idx_store.pair_view()` 里 `dates = sorted(set(ra) & set(rb))` 取交集，
  不另写判据。中证红利最早到 2005，科创综指 2020 才有 ⇒ 那一组就从 2020 开画

### 指数一览：七张卡 + 七条线

七大指数（上证 / 深证成指 / 创业板指 / 沪深300 / 中证500 / 科创50 / 科创综指）
各一张卡（现价 + 涨跌幅），下方七条归一化走势线按日期**并集**对齐（停牌/未上市留 null），
区间可切 半年 / 1年 / 2年 / 全部。

### 新增 `quant_terminal/idx_store.py`：指数长历史的本地存档

- `IDX_INFO` 8 条（7 大 + 中证红利 `sh000922`）、`PAIRS` 三组、`FEATURE_CODES`
- **`fetch_deep()`**：腾讯 `_fqkline_req(code, count='2000', end=...)` **分段往前翻页**，
  每页 2000 根，遇「本页不满 2000」或「起点不再前移」即停 ⇒ 能一直拼到上市日
- **`deepen()` 按起点日期判，不是按行数** —— `ensure(min_rows)` 的判据对 2018 起的老库无效
  （库里已有 2049 行，但起点是 2018 而不是 2005）
- `pair_view()` 用交集取短板；`sync()` 只拉末 10 根比对后追加
- 回补实测：**中证红利 5314 根 / 2005-01-04 起**（原 2000 根 / 2018-08 起）、
  **创业板指 3999 根 / 2010-06-01 起**（原 2049 根 / 2018-06 起）

### 增量补：手动 + 收盘后自动

- `POST /api/idx_sync`（body `{"codes":[...], "deep":1}`）给手动/脚本用
- **`_idx_auto_sync()`**（`server.py`）：打开指数页或跑预热时，若「今天还没补过」且
  「已过 15:06」，就起 daemon 线程补数 —— 页面永远不等它。盘中跳过，因为腾讯给的
  当日是 forming bar

### 三个踩过的坑

1. **`readTheme()` 是副作用函数、没有返回值** —— `var TH2 = readTheme()` 拿到 `undefined`，
   后面读 `TH2.gold` 抛 `Cannot read properties of undefined (reading 'gold')`，
   两张图一张都画不出来，界面只剩「渲染失败」。必须 `readTheme(); var TH2 = TH;`
2. **`mktSetPage()` 白名单漏一页就静默回 overview**，不报错
3. **自检「旧写法是否已消失」不能数全文子串** —— 本文件 `<div>` 与 `</div>` 本来就
   732/734 不等、注释里还引用过 `'\n'`。改成「增量配平」：
   `(out.count('<div')-src.count('<div')) == (out.count('</div>')-src.count('</div>'))`

### 接口

| 接口 | 说明 | 实测 |
|---|---|---|
| `GET /api/idx_pairs` | 三组元信息（含各自起点、根数、ready） | 0.05s |
| `GET /api/idx_pairs?a=&b=` | 两组收盘价 + 比值序列 | 0.05s（3999 根） |
| `GET /api/idx_list?limit=&codes=` | 指数一览（默认七大） | 0.14s |
| `GET /api/idx_meta?code=` | 单只存档元信息 | 0.03s |
| `POST /api/idx_sync` | 手动增量/深补 | 3.3s（三条全 noop） |



### 附：常用指数长历史勘察（40 个候选，腾讯分段回补实测）

| 代码 | 名称 | 起点 | 根数 |
|---|---|---|---|
| sh000001 | 上证指数 | 2002-03-08 | 6000 |
| sz399001 | 深证成指 | 2002-03-08 | 6000 |
| sh000010 | 上证180 | 2002-03-08 | 6000 |
| sh000016 | 上证50 | 2004-01-02 | 5557 |
| sh000300 | 沪深300 | 2005-01-04 | 5314 |
| sz399905 | 中证500 | 2005-01-04 | 5314 |
| sh000852 | 中证1000 | 2005-01-04 | 5314 |
| sh000906 | 中证800 | 2005-01-04 | 5314 |
| sh000015 | 红利指数 | 2005-01-04 | 5314 |
| sh000922 | 中证红利 | 2005-01-04 | 5314 |
| sz399321 | 国证红利 | 2005-01-04 | 5314 |
| sh000825 | 中证央企红利 | 2005-01-04 | 5314 |
| sh000819 | 有色金属 | 2005-01-04 | 5314 |
| sh000807 | 食品饮料 | 2005-01-04 | 5314 |
| sh000903 | 中证A100 | 2006-01-04 | 5072 |
| sz399005 | 中小100 | 2006-01-24 | 4938 |
| sz399324 | 深证红利 | 2006-01-24 | 5058 |
| sh000932 | 中证主要消费 | 2009-07-03 | 4223 |
| sh000933 | 中证医药卫生 | 2009-07-03 | 4223 |
| sh000934 | 中证金融 | 2009-07-03 | 4223 |
| sh000935 | 中证信息 | 2009-07-03 | 4223 |
| sz399006 | 创业板指 | 2010-06-01 | 3999 |
| sz399102 | 创业板综 | 2010-06-01 | 4000 |
| sh000009 | 上证380 | 2010-11-29 | 3882 |
| sh000991 | 全指医药 | 2011-08-02 | 3716 |
| sh000827 | 中证环保 | 2012-01-04 | 3613 |
| sz399303 | 国证2000 | 2014-03-31 | 3075 |
| sz399673 | 创业板50 | 2014-06-18 | 3022 |
| sz399975 | 证券公司 | 2015-08-11 | 2739 |
| sz399967 | 中证军工 | 2015-08-11 | 2739 |
| sz399971 | 中证传媒 | 2015-08-11 | 2739 |
| sz399812 | 养老产业 | 2015-08-20 | 2732 |
| sh000680 | 科创综指 | 2019-12-31 | 1669 |
| sh000698 | 科创100 | 2019-12-31 | 1669 |
| sh000688 | 科创50 | 2020-01-02 | 1668 |

**结论**：绝大多数常用宽基都能回溯到 **2005 年**（腾讯分段翻页，不是只有 2018 起）；
只有真正晚发布的指数（科创板系 2019/2020、创业板系 2010）受上市日限制。

---

## v2.358d — 2026-11-21

### 大盘云图打开延迟（0.36 秒见粗版 / 1.9 秒全量 / 同参重开 3ms）

**症状**：点「大盘云图」要等 3 秒以上，中途屏幕上什么都没有。

**测量结论（先测后改）**
- 后端不是瓶颈：存档接口 `GET /api/snapshot?name=yuntu_industry` 20~50ms，`yuntu.build()` 只有 0.09 秒。真要 6 秒的是 `board_rank._facts()`（扫 5,585 个 CSV，1,800 秒缓存，全站共享），而存档路径根本绕开了它。
- 存档后端早就写盘了（启动预热 `_pw_yuntu()`），**但前端 `ytLoad()` 从来不读**。
- 真正的耗时是 ECharts 首次 `setOption`：5,585 只个股的全量 option 1.05 MB / 1.7 万个图元，实测 **983 / 1087 / 1300 ms**（三次独立测量），这段时间 canvas 一片空白。

**改动（v2.357 / v2.357b / v2.357c / v2.358 / v2.358b / v2.358c / v2.358d）**
1. `ytOpenFast()`：先 `GET /api/snapshot?name=yuntu_<kind>` 立刻画存档，再 `ytLoad(false)` 拉真数据覆盖。
2. `ytRender()` 加签名守卫 `[ts | kind | depth | weight | sqrt]`，同参数直接返回 —— 关窗再开实测 **3ms / 0 次 setOption**。
3. `echarts.init` 直接传 `width/height`，删掉其后那句 `resize()`（实测 200~800ms 白花）。
4. 后端 `/api/yuntu` 每次构建成功都 `_arc.save_window('yuntu_'+kind, d)`（此前只有开机预热写一次，界面读到的永远是开机那一刻的图）。
5. **先粗后细**：粗版 `visibleMin=1600`（282ms，3,419 个图元）先出整体红绿分布，再出全量。
6. `#yt-msg` 文案：存档画完显示「存档 00:53 · 正在拉最新…」，真数据到了清空。

**三个必须守住的细节（都是实测反证踩出来的）**
- 粗版和细版**必须让出一帧**（`requestAnimationFrame`）。两次 `setOption` 挤在同一个同步任务里，浏览器根本没机会刷中间结果，实测反而更慢（1010ms → 2202ms）。
- 粗版只在「图表刚建」或「口径四元组变了」时画（`YT.needCoarse`）。真数据覆盖时跳过它 —— 用户此刻正看着上一版，再画一遍粗图纯属多占 170ms。
- 粗版必须**另建一份 option** 再改 `visibleMin`，不能复用 `_opt`（会被改脏，`ytFitLabels` 还要用它）。

**自检脚本的两个坑（写给以后写补丁的人）**
- 补丁脚本漏写 `rep(...)` 调用 ⇒ `EDITS` 是空的，dry-run 打印「命中 0/1」却因为检查串本来就在文件里而报「全 OK」。现在已经加 `EDITS 条数 = 0 就 return 1` 的硬断言。
- `old` 锚点按记忆拼会命中 0（实际行尾还带着注释）——**锚点必须从磁盘现读的原文里抄**。

---

## v2.356 — 2026-11-21

**大盘云图：文字与方块错位。**

### 根因

`ytBuildOption()` 把三层（一级行业 / 二级板块 / 个股）全画在一棵树里，于是 5,585 只个股
在约 170 万像素里必然出现 **8~20px 宽的块**，而一个汉字就 10px 宽；ECharts treemap 的
`label` 在这些窄块里**照样把整串字画出来**，压到邻居块上。

`YT.depth='tx'`（默认两档）实测越界 **0 处** —— 问题只出现在 `code` 档。

### 三种常规办法全部证伪（已写进代码注释，别再试）

1. `visibleMin` 12 / 120 / 400 / 900 / 1600：叶子数 5584→405，但越界恒 20
   ⇒ 它只决定「画不画太小的块」，留下的块不会变大；
2. `label.width` / `label.minMargin` / `overflow:'truncate'|'break'`：文字宽仍 40px
   ⇒ treemap 的 label **不走这条裁剪路径**；
3. `upperLabel.width:80|100`：同样无效。

### 有效解法 = 两遍法

关键前提：`setOption()` 返回时布局**已经算完** —— 紧接
`getModel().getSeriesByIndex(0).getData().tree.rootNode()` 递归 `n.getLayout()`
就能拿到每个节点的真矩形。

1. `setOption(opt, true)`
2. 递归读 `getLayout()`，按真宽高决定每个节点显示什么，覆盖写回 `series.data` 的
   `label` / `upperLabel`
3. `setOption({series:[{data}]}, false)`，最多 3 遍

实测第 1 遍改 **5,705** 个 / 第 2 遍 **5** 个 / 第 3 遍 **0** 个收敛，越界 **0 处**。
新增 `ytFitLabels(opt)` / `ytRefit()`，`YT.opt` 存 option，窗口 resize 后重跑。

### 三档策略（个股）

- `width >= 名字长*10+10 && height >= 30` → 名 + 换行 + 涨跌幅
- `height >= 13` → 只名字
- 否则**不画**，靠 hover tooltip + 点击切 K 线

二级板块的 `upperLabel` 放不下时同样关掉。

### v2.356b

m2 模式早期用 `delete o3.label` 回落到全局 formatter，块宽只比名字宽一点点时
`overflow:'break'` 会把**名字本身**折开（出现 `邮储银 / 行 / +1.05 / %` 4 行碎块）。
改为给**显式 label + 真换行**，宽度需求从 `+2` 提到 **`+10`**（左右各留 5px），
两行高从 `26` 提到 **`30`**。

### 取证方法论（复用）

- 图元只有 `rect`（17,097 个）与 `tspan`（666 个），**没有 `type:'text'`**；
  `rect` 的 `el.x/el.y` 是 0（坐标在 group 上），真实尺寸用 `el.shape.width/height`。
- 文字全局盒 = `el.getBoundingRect().clone()` + `applyTransform(el.getComputedTransform())`。
- 配对要用「名字前缀 + 最小面积」，**不能用「最小包含中心点的 rect」**
  （会被兄弟 rect 误判出 16~20 个假阳性）。
- `#k-code` 默认自带值，判断「点击是否切了股票」要先 `e.value=''`。
- 连续多次 `setOption` 实验后 `ec.getOption()` 的 series 可能变 0 个
  ⇒ 先 `ytRender()` 重建再测。

- 只改前端，刷新即可。

---

## v2.355 — 2026-11-20

**大盘云图个股方块上的字。**

### 修复

1. **方块上显示出字面量的 `\n`** —— 个股 `label.formatter` 写的是 `'\\n'`，在 JS 里那是**「反斜杠 + n」两个字面字符**，不是换行，于是方块上直接印出 `长鑫科技\n-6.24%`。上一级（行业）和下一级（细分板块）的 `upperLabel` 用的都是空格，只有个股这一处写错。
   改成空格分隔。

2. **顺带把 `overflow` 由 `truncate` 改为 `break`** —— 只把 `\n` 换成空格的话，方块不够宽时 ECharts 会把整行截断，变成「工商银行  +」（名字后面拖一个孤零零的加号）。`break` 让它按可用宽度自动折行，名字和涨跌幅都完整。

### 说明

- 只改前端，刷新即可。

---

## v2.354 — 2026-11-20

**大盘云图两处收尾。**

### 修复

1. **标题栏与图之间那条无字灰带** —— ECharts `treemap` 的 `levels[i]` 是**按 depth 从 0 开始匹配**的，depth 0 是它自动生成的虚拟根节点，不是我们的一级行业。原来的层级配置写在 `levels[0]`，于是那个看不见的根节点被套上 20px 标题带 + 2px 边距，formatter 又因 `!d.sname` 返回空串 ⇒ 一条**没有任何文字的灰带**白占 22px，还把整棵树往下推。
   修法：`levels` 最前面补一层「根层」（`upperLabel:{show:false}` + `gapWidth/borderWidth:0` + `borderColor:transparent`），原三层顺次下移一位。修后一级节点 y=0，数据区顶满。

2. **左栏「大盘云图」按钮缺 2px 色条、缺开合扫色动画** —— v2.321 的色条/悬停底、v2.327 的 `.hd-sweep` 三处选择器列表都写于该按钮之前，漏了 `#yt-hd`。补进去即与「市场总览」「连板梯队」完全一致；`hdRefreshAll()` 的 ids 里早就有它，所以 `--hd-c` 会自动跟随标题字色（紫 `rgb(160,128,240)`）。

### 说明

- 只改前端，无需重启服务。
- 顺带把「大盘云图」的会话记录里几条与 leafDepth / 概念一层 / 行业三层相关的坑做了压缩，内容未丢。

---

## v2.353 — 2026-11-20

### 新增：大盘云图

左栏「市场总览」与「连板梯队」之间新增紫色入口「大盘云图」。窗口四条边直接对齐**最大化后的「多股同列」**
（`left:0` / `top:#hd.bottom` / `right:#pnl-right.right` / `bottom:window.innerHeight`），因为云图信息密集，
要尽量大的画布。

参考 [wenyuanw/a-share-heatmap](https://github.com/wenyuanw/a-share-heatmap)（MIT）。不过我们这边
`echarts.min.js` 是 5.5.0、**自带 treemap**（内置 squarified 布局，比它的二分平衡切分更规整），
所以只借它的产品形态，没抄布局算法。

- **行业云图**：三层 一级 90 → 二级 257 → 个股 5585。一级涨幅按**成分股流通市值加权**（不是二级等权）。
- **概念云图**：只有一层 351 个板块。之所以不摊个股：实测 5588 只票平均属于 **9.5** 个概念
  （归属条目 53,279 条），摊到个股等于同一只票画 9 遍、市值重复计 9 倍，且要画 5.3 万个矩形必卡死。
  概念节点只给「涨幅最高那只」做线索。
- **面积口径**：流通市值 / 成交额 / 等权，外加 **√ 压缩**。按流通市值线性算，全市场有
  **1,177 只个股（21%）面积不到 40px²，连两个字都放不下**；取 √ 后只剩 3 只 —— 所以默认开 √。
- 点任意方块 → 右侧 K 线切到该股并**自动收起云图窗口**（窗口 `left:0` 会把中栏整片盖住）。
  数据留在 `YT.cache` 里，再点「大盘云图」回来是毫秒级。
- 新模块 `quant_terminal/yuntu.py`；新接口 `GET /api/yuntu?kind=industry|concept[&force=1]`；
  启动预热新增 `大盘云图` 一步（复用已焐热的 `board_rank._facts()`，0.7 秒 vs 冷启 6.9 秒）。

### 修：板块下钻的「沪深科创」勾选框变灰无法点选

v2.252 给竞价打板加的置灰规则只判 `window._scanMode`，而**板块下钻不改 mode** —— 上次跑过竞价打板，
进下钻后四颗框仍然 `disabled=true` + `opacity:0.35`；而且 `applyBoardFilter()` 里那条
`if(_scanMode==='auction')return list;` 在下钻时同样生效，框就算点亮也**勾什么都不会筛**。

修法：两处判据都补上「且当前不是下钻（`maMembers===null`）」，并让 `renderMaMembers()` 开头重算灰态。
保留原设计 —— 竞价打板**自己的扫描列表**照旧置灰不筛（候选池本就只有沪深主板）。

### 两条踩坑（写给未来的自己）

1. **ECharts treemap 的 `leafDepth` 是「一次显示几层就允许往下钻」的闸门，不是「画到第几层」**。
   不设 = 整棵树一次全画出来（正是我们要的形态）；设 `1` = 只画第一层（90 个没有字的方块）；
   设 `2` = 两层带 `▶` 可点进去、板块名被挤成「▶ 数…」。**这一行绝不能加**，钻取交给
   `nodeClick:false` + 自己的 click 回调。
2. **自检数「旧写法是否已消失」时绝不能数全文子串** —— 补丁的注释里往往就原文引用了旧代码。
   这次 `_yt353c.py` 的自检因为注释里写了 `leafDepth` 这个词而误报 BAD；改成只数代码行
   （`out.count('leafDepth:') == 0`）才对。同一个月里 v2.351j 也栽在同一件事上。

---

## v2.352 — 2026-11-20

**板块下钻的「沪深科创」勾选框变灰、点不动，勾了也不筛。** 用户报的是「怎么变暗无法点选了」。

### 修复

- **`boardFilterSync()` / `applyBoardFilter()` 的判据只看 `window._scanMode`**。
  这两个函数是 v2.252 给「竞价打板」加的置灰规则 —— 竞价打板的候选池只有沪深主板，
  没有科创/创业，所以把四颗框置灰并跳过筛选。
  但**板块下钻不改 `_scanMode`**（还停在上次扫描的模式），于是：上次跑过竞价打板，
  进下钻后四颗框仍然 `disabled` + `opacity:0.35`；而且 `renderMaMembers()` 里从来没调过
  `boardFilterSync()`（全文件只有 `renderTable()` 一处调），连重新判一次的机会都没有。
- 更阴的是第二条：`applyBoardFilter()` 第一行就是竞价早退 `if(_scanMode==='auction')return list;`，
  下钻时同样生效 ⇒ **框就算点亮了，勾什么都没有效果，而且静默无提示**。

修法：两处判据都补「且当前不是下钻（`maMembers===null`）」，
再在 `renderMaMembers()` 开头补调一次 `boardFilterSync()`。

**保留原设计**：竞价打板自己的扫描列表照旧置灰不筛 —— 它的候选池本来就是沪深主板。

- **`v2.352b` 气泡文案不清除**：第一版写 `box.removeAttribute('title')` 无效。
  本终端有个自建机制，初始化时把 `title` 摘走存进 `data-bs-tip` 再由它渲染气泡
  ⇒ 进下钻后 `title` 是 null，但 `data-bs-tip` 还挂着「这 4 个框不起作用」，
  框已经能点了，提示还留在那儿误导人。
  改成 `title` / `data-bs-tip` / `data-tip-orig` **三个属性一起写、一起清**。

### 验收

| 场景 | 结果 |
|---|---|
| 竞价打板扫描列表 | 置灰 + 有提示（原设计保住） |
| 板块下钻（mode 仍是 auction） | 四颗框可点、提示清空 |
| 只勾沪深 | 只剩沪深主板 |
| 只勾科创 | 只剩科创板 |
| 真实点击「科」 | 表格行数 2 → 3 |

---

## v2.351 — 2026-11-20

**更新功能大修。** 起因是另一台测试机（Windows + Python 3.13 + 没装 Git for Windows）
的「检查更新 / 更新版本」两天都用不了。四个问题逐条查实，全部修掉。

### 修复
- **没有 git 也能查更新**（问题 1）—— 全工程只有两处调 git、都写死 `'git'`，没装 Git 就
  `FileNotFoundError`。新增 `find_git()` 三级回退（PATH → 安装目录 → 各盘 PortableGit），
  并且「检查更新」改走 **HTTP 通道**：`raw.githubusercontent.com` 读 VERSION、
  `api.github.com/repos/.../tags` 读 tag 列表，三路并发只要 **0.5 秒**；
  `git ls-remote` 退为兜底（实测最坏要 90 秒）
- **运行时文件不再阻塞更新**（问题 2）—— 原来 `git status` 里只要有内容就拒绝更新，
  而其中绝大多数是程序自己生成的（`kline_data/*.csv` 追加、各类 `*_cache.json`、`logs/`）。
  新增 `classify_dirty()` 四分类：`runtime` 自动 stash → pull → pop，
  `config`（`data_sources.json` 等）拒绝，`source` / `other` 拒绝并说明原因
- **pull 之前先做三方预演**（问题 3）—— 移植 TSP `scripts/upgrade_check.py` 的思路：
  `git merge-tree --write-tree --merge-base` 预演当前分支与远端的合并，提前告知
  「远端也改了你改过的 N 个文件，其中 M 个会文本冲突」。不再等 pull 报
  `Your local changes would be overwritten by merge` 才发现
- **没有 git 时用 zip 兜底**（问题 4）—— `_up_zip_update()` 下载
  `codeload.github.com/.../zip/refs/heads/main`，只覆盖 `.py/.html/.js/.vbs/.ico/.css`，
  **显式跳过 `data_sources.json`，只允许 `quant_terminal/` 前缀**，
  被覆盖的原文件先备份到 `_bak_zip_<时间戳>/`
- **🔴 「更新版本」按钮从 v2.340 起就是死的** —— `dsVerPull()` 里写的是
  `api('/api/version/pull',{method:'POST'})`，而 `api()` 的签名是 `function api(p)`，
  **第二个参数被静默丢掉** ⇒ 实际发出的是 `GET` ⇒ 路由是 POST-only ⇒ 404。
  更阴的是 404 的 body 是 `{"error":"Not found"}`，`r.json()` 照样解析成功，
  不进错误分支 ⇒ 界面永远只显示「更新失败」，一个字原因都没有。改成 `post()`

### 新增
- `version.py` 的 `merge_check()` / `dirty_breakdown()` / `find_git()` / `remote_info_http()`
  都可以单独调用，便于排查
- `/api/version` 多返回 `git: {ok, path, how}` 与 `repo_ok`；设置窗版本行多一颗
  `#ds-ver-git`，一眼看出本机是「git 副本」还是「无 git · 走 zip 覆盖」

### 安全
- **zip 兜底有版本护栏**：本机版本 ≥ 远端时**拒绝覆盖**。
  自用版没有 `.git`（不是 git 副本），而它通常比远端还新（远端是自己推上去的快照），
  不护栏就会把自己 1.28 MB 的 `terminal.html` 降级成远端旧版
- `.gitignore` 补 4 条：`quant_terminal/logs/`、`kline_data/*_cache.json`、
  `kline_data/.mcap_written.json`、`kline_data/ai_market_recaps.json`

### 说明
- `git merge-tree --write-tree` **有冲突时返回码是 1**（不是 0），
  而项目里 `_git()` 的契约是「rc==0 才算成功」—— 第一版复用它导致现代形态永远拿不到结果、
  `how` 永远是 `legacy`。新增 `_git_local()`（本地只读命令专用，单次、不走代理、
  returncode 原样返回）解决
- `version.compare(local, remote)` 返回的是**远端视角**：`newer` = 远端更新、
  `older` = 本机更新、`same` = 一样。zip 护栏第一版把这两个方向写反了，
  结果「本机更新」时界面显示「已经是最新的」，功能对但话说不清


---

## v2.349 — 2026-11-20

本版把自用版 **v2.343 ~ v2.349** 全部同步过来。原始小版本号保留在括注里，
方便对回开发日志；开源仓库只发汇总的里程碑 tag。

### 新增
- **多股同列（v2.346）** —— 一个窗口里并排看多只股票/指数/板块的日 K 与分时。
  支持 2×1 / 2×2 / 3×3 三种布局，每格可独立切换标的，右键菜单四项操作，
  双击单元格切换日 K ⇄ 分时
  - 任意股票列表右键「加入多股同列 ›」可把当前行加进指定布局的第一个空位（v2.347）
  - 格子可以**左键长按 350ms 拖动**与其他格子互换（v2.347）
  - 标题栏 ⟳ 与 ✕ 之间新增**最大化 / 还原**按钮（v2.347）
  - 窗口打开期间**每 10 秒**把全部布局的行情汇总落盘一次（覆盖式），关窗即停（v2.347）
  - 分时格新增：**右侧涨跌幅刻度**、**昨收 0 轴与现价线**两端固定显示涨跌幅（v2.347e~g）；
    鼠标移入时按 x 轴画**竖虚线 + 该时刻涨跌幅药丸**（v2.347h~k）
- **板块实时（v2.348）** —— 行业板块与概念板块**融合成一个窗口**，顶部两颗 tab 切换，
  当前档高亮、另一档变灰；两档各自缓存（含选中板块与成分股），切档不重算不闪；
  打开后**同时预拉另一档**、时间戳共用一颗；上次看的是行业还是概念记在
  `localStorage['qt_board_kind']`，刷新后还原
- **悬停分时批量拉取（v2.349）** —— 原来是「悬停一个目标就发一次请求」，
  连续看几个就频繁打接口。现在改成三层：
  - **L1 按 key 各自 20 秒冷却**（不是全局 20 秒一次，否则连看多只时后面的全卡住）
  - **L2 队列攒批**：光标停的 P0 目标单独一条快车道（攒 120ms 就发），
    其余预取攒 200ms 一批、单批上限 40
  - **L3 三级预取**：P0 光标那只 / P1 同列上下各 2 行 / P2 整页 + 其余 6 个指数
  - 后端新增 `POST /api/mini_minute/batch`（8 并发 + 失败项**串行重试一次**，避开同花顺偶发 502）
  - 两条保险：**预取结果不写 localStorage**（一只 7KB × 整页 30 只 = 210KB，会撑爆配额）；
    批量期间**不逐只写盘**，整批结束写一次（`_MINI_DEFER` 计数）

### 变更
- 左栏按钮：原「行业板块」改名 **「板块实时」**，原「概念板块」换成 **「多股同列」**；
  K 线工具栏的「田」按钮摘除（入口挪到左栏，功能不变）
- 悬停分时内存缓存上限 `_MINI_MAX` 300 → **1200**（预取一次整页 30 条，300 条不到十分钟就被挤光）

### 修复
- **`miniShow` 切走再切回会重复请求** —— `_MINI.ts` 被无条件清零，被当成「从没拉过」，
  既多发一次请求还闪一下「首次加载」
- **批量接口静默失败** —— `ThreadPoolExecutor` 只在别的函数内部局部 import，
  模块顶层没有 ⇒ `NameError` 被 `try/except` 兜成 HTTP 200 + `{ok:false}`。
  **教训：本模块顶层没有的符号，新函数里必须自己 import；被兜住的异常必须落日志，否则就是假成功**
- **P0 被预取堵住** —— 第一版把光标那只和 19 只预取挤在同一批，整批 5.9 秒才出图
  （改造前单只只要 0.44 秒）。拆出 P0 快车道后回到 **1.6 秒**
- **分时竖虚线在 150% DPI 下完全不可见** —— `border-left:1px dashed` 被算成 `0.666667px`，
  抗锯齿后一个实心像素都占不到（`getComputedStyle` 仍报 1px）。
  改成 `width:1px` + `repeating-linear-gradient` 才能画出来。
  **以后画 1px 细线一律用 width + 背景渐变，别用 border**
- **板块窗口切档后右栏空白** —— 状态条还挂着上一档数字、新档 `selected` 为空，且不报错

### 说明
- 本版是**代码同步**，不涉及数据格式变更；K 线 CSV 仍是 9 列纯 LF、`volume` 单位仍是手
- 自用版与开源版的差异仅剩 `quant_terminal/data_sources.json`（开源版不带任何 Key）

---

## v2.342 — 2026-11-18

### 修复
- **pythonw 下服务起子进程会弹黑窗口** —— 终端版本检查、快照导入、股东户数抓取
  等四处 \subprocess\ 调用在 \pythonw\ 环境下会闪出 cmd 窗口。
  统一给它们加 \creationflags=CREATE_NO_WINDOW\（非 Windows 平台不传该参数）

## v2.340 — 2026-11-18

首个带版本机制的版本。

### 新增
- **`VERSION` 文件**：版本号唯一真源，代码里不写死
- **`quant_terminal/version.py`**：版本读取 / 比较 / 检查更新 / 一键更新
- **数据源窗口底部版本区**：显示当前版本与构建日期，带「检查更新」「更新版本」两个按钮
- **`GET /api/version`**：本地版本 + 构建日期（不联网）
- **`GET /api/version/check`**：去 GitHub 查有没有新版本
- **`POST /api/version/pull`**：`git pull --ff-only` 拉取最新代码

### 设计说明
- **为什么检查更新走 git 而不是 HTTP API**：实测本机 `github.com` 直连 200 / 1.8 秒；
  而 `api.github.com` 与 `raw.githubusercontent.com` 直连、走代理**全部连不通**
  （`/raw/` 会 302 跳到 raw 域名，同样不通）。所以只能用 `git ls-remote`，
  它走 `github.com:443` 的 git 协议，是唯一稳定的通道。
- **`ok` 与 `status` 分开返回**：「网络不通」和「已是最新」是两件事。
  合成一个布尔值时，断网会显示「已是最新」，人就再也不会手动更新了。
- **一次 `ls-remote` 拿全量 refs**：直连会被 RST，单次调用最坏要走
  「直连→代理→重试→代理」四趟。原来查 head 和查 tag 各调一次 = 最坏 348 秒，
  合并成一次后 **1.1 秒**。
- **一键更新有三道护栏**：①不是 git 副本（zip 版）⇒ 提示去网页下载
  ②本地有未提交改动 ⇒ 拒绝（强拉会静默冲掉，本仓库无备份）
  ③网络失败 ⇒ 原样回传 git 的 stderr，不包装成「未知错误」

### 修复
- 数据源窗口底部按钮组后面接版本区时，缩进层级要跟着 `h+='...'` 串走，
  不能直接插函数（踩过：把 `renderDSWin` 的字符串拼接切开，整块 JS 语法错）