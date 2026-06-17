# PTrade 平台踩坑记录 (ETF MACD 策略)

> **PTrade 完整 API 文档已就位**: 调用 `Skill: PTrade` 加载。
> 以下是在此策略开发中实际踩过的坑。

## order() 返回值 → 已文档化于 trading-functions.md

- **坑**: PTrade `order()` 返回**字符串**（订单ID），不是 Order 对象
- **确认**: PTrade 文档明确 `order()` 返回 "Order对象中的id(str)"
- **对策**: 不要对返回值做属性访问。日志用 `current_price`

## Position 对象属性 → 已文档化于 common-objects.md

- **坑**: PTrade Position 用 `cost_basis`，不是 `cost_price`
- **确认**: PTrade 文档 Position 属性列表: `sid, enable_amount, amount, last_sale_price, cost_basis, today_amount, business_type, update_time`
- **对策**: `pos.cost_basis` 取值，`pos.amount` 判持仓数量

## get_history include 参数 → 已文档化于 market-data.md

- **坑**: `include=True` 返回 N+1 条（含当日），`include=False` 返回 N 条
- **对策**: 对齐 JQ 逻辑用 `include=False`

## 手续费配置 → 已文档化于 strategy-engine.md

- **PTrade 提供**: `set_commission(commission_ratio=0.0003, min_commission=5.0, type="STOCK")`
- ETF 默认佣金费率 0.0008（万八），比股票 0.0003（万三）高
- JQ 等效: `set_order_cost(OrderCost(open_tax=0, close_tax=0.001, open_commission=0.0003, close_commission=0.0003, close_today_commission=0, min_commission=5))`

## 滑点配置 → 已文档化于 strategy-engine.md

- 固定滑点: `set_fixed_slippage(fixedslippage=0.02)` — 成交价±0.01
- 比例滑点: `set_slippage(slippage=0.001)` — 成交价±委托价×0.0005
- JQ 等效: `set_slippage(FixedSlippage(0.02))`

## 证券代码后缀 → 已文档化于 data-dictionaries.md

| 市场 | 全称 | 简称 |
|------|------|------|
| 上海 | `.XSHG` | `.SS` |
| 深圳 | `.XSHE` | `.SZ` |
| 指数 | `.XBHS` | — |

- `set_benchmark` 指数必须用 `.XBHS`

## 已修复的问题列表

1. `pos.cost_price` → `pos.cost_basis` (AttributeError — 文档已确认)
2. `include=True` → `include=False` (数据窗口对齐 JQ)
3. `o.price` → `current_price` (order 返回字符串无 price 属性 — 文档已确认)
