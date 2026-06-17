# -*- coding: utf-8 -*-
"""ETF 信号规则策略 v2 —— PTrade 版本 (分钟模式，9:31 调仓，止损一日一查)

A股买入: MA10金叉MA20 + 价格>MA50
跨境买入: MA5金叉MA10 + 价格>MA20
卖出统一: MACD死叉 + DIF从20日高点回落>=30%
仓位: 等权, 最多5只
风控: 组合12%熔断休息20天 + HS300<MA200清仓 + -8%硬止损(日级)

与 JQ 版对齐:
  - JQ handle_data 在开盘执行，data[etf].close = 昨收，order 以开盘价成交
  - PTrade 分钟模式: run_daily(time='09:31') 在第一个分钟 K 线执行
  - 信号全部基于昨日数据 (include=False)
  - 止损仅在 daily_run(9:31) 检查一次，对齐 JQ 日线一日一查
  - handle_data 为空，不做每分止损（避免日内波动震出）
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
DEBUG = True  # 调试日志：输出信号值对比 JQ


def initialize(context):
    set_benchmark('000300.XSHG')
    set_universe(ETF_POOL)
    run_daily(context, daily_run, time='09:25')  # 集合竞价挂单，撮合开盘价
    g.week = -1
    g.peak = 0
    g.breaker = 0


def _indicators(etf):
    """返回 (dif, dea, ma5, ma10, ma20, ma50, close_series)。不含当日。"""
    try:
        df = get_history(LOOKBACK, '1d', ['close'], etf, include=False, fq='pre')
    except Exception as e:
        log.warning('[指标] %s get_history 异常: %s' % (etf, str(e)))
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
    return dif, dea, ma5, ma10, ma20, ma50, c


def handle_data(context, data):
    """分钟模式必需，止损已统一到 daily_run（对齐 JQ 日线一日一查）"""
    pass


def daily_run(context):
    """每天 9:31 执行：熔断 + 止损 + 周五调仓。9:31 第一根分钟 K 线，撮合价 ≈ 开盘价"""
    d = context.blotter.current_dt
    today = d.strftime('%Y-%m-%d')
    tv = context.portfolio.portfolio_value

    g.peak = max(g.peak, tv)

    # ---- 熔断 ----
    if g.breaker > 0:
        g.breaker -= 1
        for etf in ETF_POOL:
            pos = get_position(etf)
            if pos is not None and pos.amount > 0:
                order_target(etf, 0)
        return
    if g.peak > 0 and (tv - g.peak) / g.peak <= -0.12:
        dd_pct = (tv - g.peak) / g.peak * 100
        g.breaker = 20
        g.peak = tv
        log.warning('[熔断] 组合回撤%.1f%% > 12%%, 清仓休息20天 | %s' % (dd_pct, today))
        for etf in ETF_POOL:
            pos = get_position(etf)
            if pos is not None and pos.amount > 0:
                order_target(etf, 0)
        return

    # ---- 止损 (用昨收) ----
    for etf in ETF_POOL:
        pos = get_position(etf)
        if pos is None or pos.amount <= 0:
            continue
        cost_price = pos.cost_basis
        if cost_price <= 0:
            continue
        hist = get_history(1, '1d', ['close'], etf, include=False)  # 不复权，与cost_basis同坐标系
        if hist is None or len(hist) == 0:
            continue
        close_price = hist['close'].iloc[-1]
        if (close_price - cost_price) / cost_price <= HARD_STOP:
            order_target(etf, 0)
            loss_pct = (close_price / cost_price - 1) * 100
            log.warning('[止损] %s | %.1f%% | %s' % (etf, loss_pct, today))

    # ---- 仅周五调仓 ----
    if d.weekday() != 4:
        return
    iso_week = d.isocalendar()[1]
    if g.week == iso_week:
        return
    g.week = iso_week

    cash = context.portfolio.cash

    # ---- HS300 MA200 大趋势过滤 ----
    h300 = get_history(205, '1d', ['close'], '510300.XSHG', include=False, fq='pre')
    in_bull = True
    if h300 is not None and len(h300) >= 200:
        ma200 = h300['close'].iloc[-200:].mean()
        in_bull = h300['close'].iloc[-1] > ma200
    if not in_bull:
        for etf in ETF_POOL:
            pos = get_position(etf)
            if pos is not None and pos.amount > 0:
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
            dif, dea, ma5, ma10, ma20, ma50, close_series = ind
            price = close_series.iloc[-1]           # 昨收
            pre_price = close_series.iloc[-2]       # 前日收
            pos = get_position(etf)
            has_pos = pos is not None and pos.amount > 0

            i = -1
            dif_peak_20d = dif.iloc[-21:-1].max()
            macd_death = dif.iloc[i - 1] >= dea.iloc[i - 1] and dif.iloc[i] < dea.iloc[i]
            dif_fading = dif.iloc[i] <= dif_peak_20d * 0.70
            macd_death_down = macd_death and dif_fading

            if DEBUG:
                is_a = 'A' if etf in A_ETF else 'X'
                ret = price / pre_price - 1
                log.info('[DEBUG] %s|%s| close[-1]=%.4f [-2]=%.4f ret=%.4f%%| DIF=%.4f DEA=%.4f| MA5=%.4f MA10=%.4f MA20=%.4f MA50=%.4f| DIF_peak20=%.4f| death=%s fade=%s| has=%s' %
                         (etf, is_a, price, pre_price, ret*100, dif.iloc[i], dea.iloc[i],
                          ma5.iloc[i], ma10.iloc[i], ma20.iloc[i], ma50.iloc[i],
                          dif_peak_20d, macd_death, dif_fading, has_pos))

            if has_pos:
                if macd_death_down:
                    sells.append(etf)
            else:
                if etf in A_ETF:
                    cross_up = ma10.iloc[i - 1] <= ma20.iloc[i - 1] and ma10.iloc[i] > ma20.iloc[i]
                    if DEBUG:
                        log.info('[DEBUG] %s 买入条件: MA10[-2]=%.4f MA20[-2]=%.4f cross=%s price=%.4f > MA50=%.4f = %s' %
                                 (etf, ma10.iloc[i-1], ma20.iloc[i-1], cross_up, price, ma50.iloc[i], cross_up and price > ma50.iloc[i]))
                    if cross_up and price > ma50.iloc[i]:
                        buys.append((price / pre_price - 1, etf))
                else:
                    cross_up = ma5.iloc[i - 1] <= ma10.iloc[i - 1] and ma5.iloc[i] > ma10.iloc[i]
                    if DEBUG:
                        log.info('[DEBUG] %s 买入条件: MA5[-2]=%.4f MA10[-2]=%.4f cross=%s price=%.4f > MA20=%.4f = %s' %
                                 (etf, ma5.iloc[i-1], ma10.iloc[i-1], cross_up, price, ma20.iloc[i], cross_up and price > ma20.iloc[i]))
                    if cross_up and price > ma20.iloc[i]:
                        buys.append((price / pre_price - 1, etf))
        except (KeyError, IndexError, TypeError, ValueError) as e:
            log.warning('[数据] %s 访问异常: %s | %s' % (etf, str(e), today))
            continue

    if DEBUG:
        buys_ranked = sorted(buys, reverse=True)
        log.info('[DEBUG] 买入排序(按昨日涨幅): %s' % ', '.join('%s=%.4f%%' % (e, r*100) for r,e in buys_ranked))
        log.info('[DEBUG] 卖出: %s' % ', '.join(sells) if sells else '[DEBUG] 卖出: 无')
        log.info('[DEBUG] ====== 信号明细结束 ======')

    # ---- 卖出: 集合竞价以开盘价撮合 ----
    for etf in sells:
        pos = get_position(etf)
        if pos is not None and pos.amount > 0:
            order_target(etf, 0)
            log.info('[卖] %s | %s' % (etf, today))

    # ---- 买入: 集合竞价以开盘价撮合 ----
    if buys and cash > 0:
        buys.sort(reverse=True)
        top = [e for _, e in buys[:TOP_N]]
        per = cash / len(top)
        for etf in top:
            hist = get_history(1, '1d', ['close'], etf, include=False)
            if hist is None or len(hist) == 0:
                continue
            price = hist['close'].iloc[-1]
            if price <= 0:
                continue
            qty = int(per / price / 100) * 100
            if qty <= 0:
                continue
            o = order(etf, qty)
            if o is not None:
                log.info('[买] %s | %d股 @ %.3f | %s' % (etf, qty, price, today))
