"""ETF MACD 趋势策略 v2 —— A股慢指标 + 等权分配 (JoinQuant)

A股买入: MA10金叉MA20 + 价格>MA50 (降假信号, 回测证实)
跨境买入: MA5金叉MA10 + 价格>MA20 (趋势市场保持灵敏)
卖出统一: MACD死叉 + DIF从20日高点回落≥30%
仓位: 等权, 最多5只
风控: 组合12%熔断休息20天 + HS300<MA200清仓 + -8%硬止损

与 PTrade 版差异:
  - JQ attribute_history 不含当日, 信号基于昨日数据, 今日执行
  - PTrade get_history(include=True) 含当日, 信号当日执行
  - JQ 科创板(588000)需 MarketOrderStyle(limit_price=hl)

回测: 2020-2026 +652%, Sharpe 0.66, 最大回撤 23.7%
"""

import pandas as pd

A_ETF = [
    '510050.XSHG',  # 上证50
    '510500.XSHG',  # 中证500
    '512100.XSHG',  # 中证1000
    '588000.XSHG',  # 科创50
    '159915.XSHE',  # 创业板
    '159949.XSHE',  # 创业板50
    '510880.XSHG',  # 红利ETF
]
X_ETF = [
    '513050.XSHG',  # 中概互联
    '513100.XSHG',  # 纳指ETF
    '513500.XSHG',  # 标普500
    '159941.XSHE',  # 纳指ETF(深)
]
ETF_POOL = A_ETF + X_ETF
LOOKBACK = 120
MIN_BARS = 60
HARD_STOP = -0.08
TOP_N = 5
DEBUG = True  # 调试日志：输出信号值对比 PTrade


def initialize(context):
    set_benchmark('000300.XSHG')
    set_option('use_real_price', True)
    set_order_cost(OrderCost(open_tax=0, close_tax=0.001, open_commission=0.0003,
                   close_commission=0.0003, close_today_commission=0, min_commission=5),
                   type='stock')
    set_slippage(FixedSlippage(0.02))
    set_universe(ETF_POOL)
    g.week = -1
    g.peak = 0
    g.breaker = 0


def _indicators(etf):
    """返回 (dif, dea, ma5, ma10, ma20, ma50)。"""
    try:
        df = attribute_history(etf, LOOKBACK, '1d', fields=['close'], df=True)
    except Exception as e:
        log.warning('[指标] %s attribute_history 异常: %s' % (etf, str(e)))
        return None
    if df is None or len(df) < MIN_BARS:
        return None
    c = df['close']
    e12 = c.ewm(span=12, adjust=False).mean()
    e26 = c.ewm(span=26, adjust=False).mean()
    dif = e12 - e26
    dea = dif.ewm(span=9, adjust=False).mean()
    ma5 = c.rolling(5).mean()
    ma10 = c.rolling(10).mean()
    ma20 = c.rolling(20).mean()
    ma50 = c.rolling(50).mean()
    return dif, dea, ma5, ma10, ma20, ma50


def handle_data(context, data):
    d = context.current_dt
    today = d.strftime('%Y-%m-%d')
    tv = context.portfolio.total_value

    g.peak = max(g.peak, tv)

    # ---- 熔断: 组合回撤>12% → 清仓休息20天 ----
    if g.breaker > 0:
        g.breaker -= 1
        for etf in list(context.portfolio.positions.keys()):
            if context.portfolio.positions[etf].total_amount > 0:
                order_target(etf, 0)
        return
    if g.peak > 0 and (tv - g.peak) / g.peak <= -0.12:
        dd_pct = (tv - g.peak) / g.peak * 100
        g.breaker = 20
        g.peak = tv
        log.warning('[熔断] 组合回撤%.1f%% > 12%%, 清仓休息20天 | %s' % (dd_pct, today))
        for etf in list(context.portfolio.positions.keys()):
            if context.portfolio.positions[etf].total_amount > 0:
                order_target(etf, 0)
        return

    cash = context.portfolio.available_cash

    # 硬止损 -8%
    for etf in list(context.portfolio.positions.keys()):
        pos = context.portfolio.positions.get(etf)
        if pos is None or pos.total_amount <= 0:
            continue
        if pos.avg_cost > 0 and (data[etf].close - pos.avg_cost) / pos.avg_cost <= HARD_STOP:
            order_target(etf, 0)
            log.warning('[止损] %s | %.1f%% | %s' %
                       (etf, (data[etf].close / pos.avg_cost - 1) * 100, today))

    # 仅周五调仓
    if d.weekday() != 4 or g.week == int(d.strftime('%W')):
        return
    g.week = int(d.strftime('%W'))

    # ---- HS300 MA200 大趋势过滤 ----
    h300 = attribute_history('510300.XSHG', 205, '1d', fields=['close'], df=True)
    in_bull = True
    if h300 is not None and len(h300) >= 200:
        ma200 = h300['close'].iloc[-200:].mean()
        in_bull = h300['close'].iloc[-1] > ma200
    if not in_bull:
        for etf in list(context.portfolio.positions.keys()):
            if context.portfolio.positions[etf].total_amount > 0:
                order_target(etf, 0)
        log.info('[熊市] HS300在MA200下, 清仓 | %s' % today)
        return

    log.info('=== 调仓 %s ===' % today)

    sells = []
    buys = []

    if DEBUG:
        log.info('[DEBUG] ====== 信号明细 %s ======' % today)

    for etf in ETF_POOL:
        try:
            ind = _indicators(etf)
            if ind is None:
                continue
            dif, dea, ma5, ma10, ma20, ma50 = ind
            price = data[etf].close
            has = etf in context.portfolio.positions and context.portfolio.positions[etf].total_amount > 0

            i = -1
            # 卖出: MACD死叉 + DIF从20日高点回落≥30%
            dif_peak_20d = dif.iloc[-21:-1].max()  # 不含最新bar，避免死叉日自身干扰
            macd_death = dif.iloc[i - 1] >= dea.iloc[i - 1] and dif.iloc[i] < dea.iloc[i]
            dif_fading = dif.iloc[i] <= dif_peak_20d * 0.70
            macd_death_down = macd_death and dif_fading

            if DEBUG:
                is_a = 'A' if etf in A_ETF else 'X'
                ret = data[etf].close / data[etf].pre_close - 1
                log.info('[DEBUG] %s|%s| close=%.4f pre_close=%.4f ret=%.4f%%| DIF=%.4f DEA=%.4f| MA5=%.4f MA10=%.4f MA20=%.4f MA50=%.4f| DIF_peak20=%.4f| death=%s fade=%s| has=%s' %
                         (etf, is_a, price, data[etf].pre_close, ret*100, dif.iloc[i], dea.iloc[i],
                          ma5.iloc[i], ma10.iloc[i], ma20.iloc[i], ma50.iloc[i],
                          dif_peak_20d, macd_death, dif_fading, has))

            if has:
                if macd_death_down:
                    sells.append(etf)
            else:
                if etf in A_ETF:
                    # A股: MA10金叉MA20 + 价格>MA50
                    cross_up = ma10.iloc[i - 1] <= ma20.iloc[i - 1] and ma10.iloc[i] > ma20.iloc[i]
                    if DEBUG:
                        log.info('[DEBUG] %s 买入条件: MA10[-2]=%.4f MA20[-2]=%.4f cross=%s price=%.4f > MA50=%.4f = %s' %
                                 (etf, ma10.iloc[i-1], ma20.iloc[i-1], cross_up, price, ma50.iloc[i], cross_up and price > ma50.iloc[i]))
                    if cross_up and price > ma50.iloc[i]:
                        buys.append(etf)
                else:
                    # 跨境: MA5金叉MA10 + 价格>MA20
                    cross_up = ma5.iloc[i - 1] <= ma10.iloc[i - 1] and ma5.iloc[i] > ma10.iloc[i]
                    if DEBUG:
                        log.info('[DEBUG] %s 买入条件: MA5[-2]=%.4f MA10[-2]=%.4f cross=%s price=%.4f > MA20=%.4f = %s' %
                                 (etf, ma5.iloc[i-1], ma10.iloc[i-1], cross_up, price, ma20.iloc[i], cross_up and price > ma20.iloc[i]))
                    if cross_up and price > ma20.iloc[i]:
                        buys.append(etf)
        except (KeyError, IndexError, TypeError, ValueError) as e:
            log.warning('[数据] %s 访问异常: %s | %s' % (etf, str(e), today))
            continue

    if DEBUG:
        ranked = []
        for e in buys:
            try:
                ret = data[e].close / data[e].pre_close - 1
            except (KeyError, ZeroDivisionError):
                ret = 0.0
            ranked.append((ret, e))
        ranked.sort(reverse=True)
        log.info('[DEBUG] 买入排序(按昨日涨幅): %s' % ', '.join('%s=%.4f%%' % (e, r*100) for r,e in ranked))
        log.info('[DEBUG] 卖出: %s' % ', '.join(sells) if sells else '[DEBUG] 卖出: 无')
        log.info('[DEBUG] ====== 信号明细结束 ======')

    # 卖出执行
    for etf in sells:
        if etf in context.portfolio.positions and context.portfolio.positions[etf].total_amount > 0:
            order_target(etf, 0)
            log.info('[卖] %s | %s' % (etf, today))

    # 买入执行: 等权分配, 按当日涨幅排序取前N
    if buys and cash > 0:
        ranked = []
        for e in buys:
            try:
                ret = data[e].close / data[e].pre_close - 1
            except (KeyError, ZeroDivisionError):
                ret = 0.0
            ranked.append((ret, e))
        ranked.sort(reverse=True)
        top = [e for _, e in ranked[:TOP_N]]
        per = cash / len(top)
        cd = get_current_data()
        for etf in top:
            try:
                price = data[etf].close
            except KeyError:
                log.warning('[买_跳过] %s data访问失败 | %s' % (etf, today))
                continue
            if price <= 0:
                continue
            qty = int(per / price / 100) * 100
            if qty <= 0:
                continue
            hl = cd[etf].high_limit
            o = order(etf, qty, MarketOrderStyle(limit_price=hl)) if etf.startswith('588') else order(etf, qty)
            if o and o.filled > 0:
                log.info('[买] %s | %d股 @ %.3f | %s' % (etf, o.filled, o.price, today))
