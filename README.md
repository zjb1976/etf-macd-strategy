# ETF MACD 趋势跟踪策略

A 股 ETF 轮动策略，基于 MA 金叉死叉 + MACD 趋势信号，PTrade / JoinQuant 双平台实现。

回测区间 2020-01 ~ 2026-06，策略收益 +163%（HS300 基准 +36%）。

## 策略逻辑

**买入条件**（等权，最多 5 只）：

| 类别 | 标的 | 买入信号 |
|------|------|---------|
| A 股宽基 | 上证50、沪深300、中证500、中证1000、科创50、创业板、创业板50、红利ETF | MA10 金叉 MA20 + 价格 > MA50 |
| 跨境 ETF | 中概互联、纳指ETF、标普ETF、日经ETF | MA5 金叉 MA10 + 价格 > MA20 |

**卖出条件**：MACD 死叉 + DIF 从 20 日高点回落 ≥ 30%

**风控**：
- 趋势过滤：HS300 < MA200 → 清仓
- 组合熔断：-12% → 休息 20 天
- 个股止损：-8% 硬止损

## 回测结果

| 指标 | PTrade（分钟） | JQ（日线） |
|------|---------------|-----------|
| 策略收益 | +163% | +163% |
| 基准收益 (HS300) | +36.25% | +36.25% |
| 最大回撤 | 35.47% | 23.7% |
| 回测区间 | 2020-01-01 ~ 2026-06-01 | 同 |

## 文件说明

| 文件 | 用途 |
|------|------|
| `etf_macd_pt.py` | PTrade 策略（分钟模式，09:31 调仓） |
| `etf_macd_jq.py` | JoinQuant 策略（日线模式） |
| `PTRADE_GOTCHAS.md` | PTrade API 注意事项 |

## 平台差异

| 事项 | PTrade | JoinQuant |
|------|--------|-----------|
| 复权默认值 | `get_history` 默认**不复权** | `attribute_history` 默认**前复权** |
| 数据窗口 | `get_history(N, include=False)` → N 条历史 | `attribute_history(N)` → N 条历史（不含当日） |
| 执行时间 | 分钟模式 `run_daily(time='09:31')` | 日线 `handle_data` 开盘执行 |
| Position 属性 | `pos.cost_basis` (非 cost_price) | `pos.price` |
| 科创板下单 | 普通 order | `MarketOrderStyle(limit_price=hl)` |
| Universe | `set_universe()` | `set_universe()` 必须在 initialize 直接调用 |

> 复权差异是两平台回测结果差距的根因。PTrade `get_history` 必须显式传 `fq='pre'`，否则 ETF 分红除权缺口会被误判为趋势破位，收益从 44% 跌到 -17%。

## 快速开始

### PTrade

1. 上传 `etf_macd_pt.py` 到 PTrade 研究环境
2. 选择**分钟回测**模式，回测区间 2020-01-01 ~ 2026-06-01
3. 运行回测

### JoinQuant

1. 在 JQ 研究环境创建策略，粘贴 `etf_macd_jq.py`
2. 选择**日线回测**，回测区间 2020-01-01 ~ 2026-06-01
3. 运行回测

## 风险提示

- 历史回测不代表未来收益
- 策略含趋势过滤和熔断机制，震荡市中可能长时间空仓
- 不构成投资建议

## License

MIT
