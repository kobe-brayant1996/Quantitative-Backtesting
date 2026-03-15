"""
============================================================
  缠论「通道趋势」回测策略
============================================================

一、策略原理
──────────
  核心思想 —— "日线通道定方向, 1H修正通道破位找信号, 15min反靠确认入场"

  与「突破反靠」策略的区别:
    - 日线方向: 不用周线, 直接从日线笔端点判断通道方向
    - 1H信号:   不找箱体/通道突破, 而是找逆向修正通道破位
    - 止损:     前高/前低(结构位), 而非固定百分比结构止损
    - 减仓:     日线背驰触发, 而非15min结构破
    - 全平:     1H结构反转(更高高+更高低 / 更低低+更低高)
    - 加仓:     无(单次入场)

二、多级别联立
────────────
  日线: 通道方向判断 (笔端点依次升高/降低)
        + classify_trend 兜底
        + 反向背驰过滤

  1H:   修正通道破位检测
        做空: 日线空 → 1H回调形成上涨修正通道(底抬高) → 新底破前底 = 破位
        做多: 日线多 → 1H回调形成下跌修正通道(顶降低) → 新顶破前顶 = 破位
        EMA方向过滤

  15min: 反靠确认
        做空: 顶分型 + 价格 < 止损位(前高)
        做多: 底分型 + 价格 > 止损位(前低)

三、仓位与风控
────────────
  开仓: 权益 × 20% / 每手保证金 = 动态手数
  止损:
    ① 硬止损 5%
    ② 前高/前低止损(结构位)
    ③ 日线反向背驰 → 减仓一半(仅一次)
    ④ 1H结构反转 → 全平

四、做空做多完全镜像
──────────────────

五、用法
────────
  控制台: python chan_channel_trend.py
  Web UI: 配合 app.py 使用 (run_backtest 接口)
============================================================
"""

import os
import numpy as np
import pandas as pd
from datetime import date, datetime as dt_cls
from collections import Counter

from chan_look_big_trade_small import (
    analyze, ema, calc_macd, check_divergence, classify_trend,
    get_15m_channel, resolve_symbol, EXCHANGE_MAP,
    WEEKLY_PERIOD, DAILY_PERIOD, SIGNAL_PERIOD, ENTRY_PERIOD,
    KLINE_COUNT, WEEKLY_KLINE_COUNT, MIN_BI_BARS, MIN_BI_BARS_15,
)

from tqsdk import TqApi, TqAuth, TqBacktest, TargetPosTask

try:
    from tqsdk.backtest import BacktestFinished
except ImportError:
    BacktestFinished = Exception


# ================================================================
#                         策略配置
# ================================================================
STRATEGY_NAME  = "缠论通道趋势"

SYMBOL         = "CZCE.SA605"

START_DATE     = date(2025, 11, 1)
END_DATE       = date(2025, 12, 30)

# 风控参数
HARD_STOP_PCT  = 5.0      # 硬止损%
POS_RISK_RATIO = 0.2      # 仓位=权益20%
COOLDOWN_BARS  = 2        # 平仓冷却
MIN_HOLD_BARS  = 2        # 最少持有
SIGNAL_EXPIRE  = 16       # 信号有效16根15min


# ================================================================
#                    策略核心函数
# ================================================================

def detect_channel_trend(strokes, min_points=2):
    """
    从笔端点判断通道方向。

    取最近12根笔, 只检查最后 min_points+1 个顶/底是否单调:
      上升通道: 最后3顶依次升高 AND 最后3底依次升高 → 1
      下降通道: 最后3顶依次降低 AND 最后3底依次降低 → -1
      否则 → 0

    返回: (direction, last_top, last_bot)
    """
    if len(strokes) < 4:
        return 0, None, None

    recent = strokes[-12:]
    tops = [s for s in recent if s[1] == 'top']
    bots = [s for s in recent if s[1] == 'bot']

    need = min_points + 1  # 需要3个点检查2段单调
    if len(tops) < need or len(bots) < need:
        return 0, None, None

    last_top = tops[-1]
    last_bot = bots[-1]

    # 只检查最后 need 个点
    ct = tops[-need:]
    cb = bots[-need:]

    tops_rising = all(ct[i][2] > ct[i - 1][2] for i in range(1, len(ct)))
    bots_rising = all(cb[i][2] > cb[i - 1][2] for i in range(1, len(cb)))

    if tops_rising and bots_rising:
        return 1, last_top, last_bot

    tops_falling = all(ct[i][2] < ct[i - 1][2] for i in range(1, len(ct)))
    bots_falling = all(cb[i][2] < cb[i - 1][2] for i in range(1, len(cb)))

    if tops_falling and bots_falling:
        return -1, last_top, last_bot

    return 0, last_top, last_bot


def get_daily_channel_direction(daily_result):
    """
    日线方向(通道优先, classify_trend兜底)。

    通道方向: 强信号, counter_div有效
    兜底方向: 需EMA同向确认, counter_div不阻止入场(仅用于持仓减仓)

    返回: (direction, has_counter_div, desc)
    """
    strokes = daily_result.get('strokes', [])
    trend = daily_result.get('trend', 0)
    trend_name = daily_result.get('trend_name', '')
    top_div = daily_result.get('top_div', False)
    bot_div = daily_result.get('bot_div', False)
    ema_t = daily_result.get('ema_trend', 0)

    ch_dir, last_top, last_bot = detect_channel_trend(strokes)

    from_channel = False
    if ch_dir != 0:
        direction = ch_dir
        from_channel = True
        desc = f"日线通道{'上升' if ch_dir > 0 else '下降'}"
    elif trend != 0 and (ema_t == trend or '趋势' in trend_name):
        # 兜底: EMA同向确认 或 classify_trend明确是"趋势"(非"盘整偏X")
        direction = trend
        desc = f"日线趋势兜底:{trend_name}"
    elif trend != 0 and ema_t != 0 and ema_t != -trend:
        # 弱兜底: trend有方向 + EMA至少不反向
        direction = trend
        desc = f"日线弱方向:{trend_name}"
    else:
        direction = 0
        desc = f"日线无方向:{trend_name}"

    # 反向背驰: 仅通道信号时阻止入场; 兜底信号时只做持仓减仓参考
    has_counter_div = False
    if from_channel:
        if direction == -1 and bot_div:
            has_counter_div = True
        elif direction == 1 and top_div:
            has_counter_div = True

    return direction, has_counter_div, desc


def detect_correction_channel_break(result_1h, daily_dir):
    """
    1H修正通道破位检测 — 策略核心。

    做空(daily_dir=-1):
      1H近期底部抬高(回调上涨通道), 新底低于前底 = 破位
      条件: bots[-2] > bots[-3](曾抬高) + bots[-1] < bots[-2](现破位)
      stop_price = tops[-1][2] (前高)

    做多(daily_dir=1):
      镜像 — 顶部降低(回调下跌), 新顶高于前顶 = 破位
      stop_price = bots[-1][2] (前低)

    注: 不做EMA过滤 — 修正期间EMA自然偏向修正方向, 过滤会误杀。
    日线方向已提供方向过滤。

    返回: (signal, stop_price, desc)
    """
    strokes = result_1h.get('strokes', [])

    if len(strokes) < 6:
        return 0, 0.0, ""

    tops = [s for s in strokes[-10:] if s[1] == 'top']
    bots = [s for s in strokes[-10:] if s[1] == 'bot']

    if daily_dir == -1:
        # 做空: 找回调上涨通道(底抬高)的破位(新底低于前底)
        if len(bots) < 3 or len(tops) < 1:
            pass  # fall through to trend alignment check
        elif bots[-2][2] > bots[-3][2] and bots[-1][2] < bots[-2][2]:
            stop_price = tops[-1][2]  # 前高作为止损
            desc = (f"1H修正通道破位做空: "
                    f"底{bots[-3][2]:.1f}→{bots[-2][2]:.1f}(抬高)→{bots[-1][2]:.1f}(破位) "
                    f"止损:{stop_price:.1f}")
            return -1, stop_price, desc

    elif daily_dir == 1:
        # 做多: 找回调下跌通道(顶降低)的破位(新顶高于前顶)
        if len(tops) < 3 or len(bots) < 1:
            pass  # fall through to trend alignment check
        elif tops[-2][2] < tops[-3][2] and tops[-1][2] > tops[-2][2]:
            stop_price = bots[-1][2]  # 前低作为止损
            desc = (f"1H修正通道破位做多: "
                    f"顶{tops[-3][2]:.1f}→{tops[-2][2]:.1f}(降低)→{tops[-1][2]:.1f}(破位) "
                    f"止损:{stop_price:.1f}")
            return 1, stop_price, desc

    # ---- 备选信号: 1H趋势共振 ----
    # 当1H的 classify_trend 方向与日线一致, 视为趋势共振信号
    trend_1h = result_1h.get('trend', 0)
    trend_name_1h = result_1h.get('trend_name', '')

    if daily_dir == -1 and trend_1h == -1:
        if len(tops) >= 1 and len(bots) >= 2:
            # 1H也偏空, 用前高做止损
            stop_price = tops[-1][2]
            desc = (f"1H趋势共振做空: {trend_name_1h} "
                    f"止损:{stop_price:.1f}")
            return -1, stop_price, desc

    elif daily_dir == 1 and trend_1h == 1:
        if len(bots) >= 1 and len(tops) >= 2:
            stop_price = bots[-1][2]
            desc = (f"1H趋势共振做多: {trend_name_1h} "
                    f"止损:{stop_price:.1f}")
            return 1, stop_price, desc

    return 0, 0.0, ""


def confirm_entry_15m(result_15m, signal_dir, stop_price):
    """
    15min反靠确认。

    做空: 最后一笔是顶分型 + 分型价格 < stop_price(不破前高)
    做多: 最后一笔是底分型 + 分型价格 > stop_price(不破前低)
    额外检查笔结构(做空不破前高, 做多不破前低)。

    返回: bool
    """
    strokes = result_15m.get('strokes', [])
    if len(strokes) < 2:
        return False

    last = strokes[-1]

    if signal_dir < 0:
        # 做空: 最后一笔是顶分型, 且价格 < 止损位(不破前高)
        if last[1] != 'top':
            return False
        if last[2] >= stop_price:
            return False
        # 额外: 检查近期顶不破前高
        recent_tops = [s for s in strokes[-6:] if s[1] == 'top']
        if len(recent_tops) >= 2 and recent_tops[-1][2] > recent_tops[-2][2]:
            # 后顶高于前顶, 趋势向上, 不适合做空
            return False
        return True

    elif signal_dir > 0:
        # 做多: 最后一笔是底分型, 且价格 > 止损位(不破前低)
        if last[1] != 'bot':
            return False
        if last[2] <= stop_price:
            return False
        # 额外: 检查近期底不破前低
        recent_bots = [s for s in strokes[-6:] if s[1] == 'bot']
        if len(recent_bots) >= 2 and recent_bots[-1][2] < recent_bots[-2][2]:
            # 后底低于前底, 趋势向下, 不适合做多
            return False
        return True

    return False


def check_1h_structural_reversal(result_1h, hold_dir):
    """
    1H结构反转 — 全平条件。

    做空持仓: tops[-1] > tops[-2](更高高) AND bots[-1] > bots[-2](更高低) → True
    做多持仓: bots[-1] < bots[-2](更低低) AND tops[-1] < tops[-2](更低高) → True

    返回: bool
    """
    strokes = result_1h.get('strokes', [])
    if len(strokes) < 6:
        return False

    tops = [s for s in strokes[-8:] if s[1] == 'top']
    bots = [s for s in strokes[-8:] if s[1] == 'bot']

    if len(tops) < 2 or len(bots) < 2:
        return False

    if hold_dir < 0:
        # 做空持仓: 更高高 + 更高低 → 结构反转(多头)
        if tops[-1][2] > tops[-2][2] and bots[-1][2] > bots[-2][2]:
            return True

    elif hold_dir > 0:
        # 做多持仓: 更低低 + 更低高 → 结构反转(空头)
        if bots[-1][2] < bots[-2][2] and tops[-1][2] < tops[-2][2]:
            return True

    return False


# ================================================================
#                    回测引擎
# ================================================================

def run_backtest(symbol=None, start_date=None, end_date=None,
                 on_event=None, stop_flag=None):
    """
    运行回测。

    参数:
        symbol: 合约代码
        start_date: 回测开始日期
        end_date: 回测结束日期
        on_event: 回调函数
        stop_flag: callable, 返回True时停止
    返回:
        (stats, trade_log)
    """
    sd = start_date or START_DATE
    ed = end_date or END_DATE
    sym = resolve_symbol(symbol, end_date=ed) if symbol else SYMBOL

    def emit(evt):
        if on_event:
            on_event(evt)

    def log(msg):
        print(msg)
        emit({'type': 'log', 'msg': msg})

    def bar_time():
        try:
            ts = kl_15m['datetime'].iloc[-1]
            if isinstance(ts, (int, float)):
                return dt_cls.fromtimestamp(ts / 1e9).strftime('%Y-%m-%d %H:%M:%S')
            return str(ts)[:19]
        except Exception:
            return ''

    log("=" * 60)
    log("  缠论「通道趋势」回测策略")
    log("=" * 60)
    log(f"  品种:       {symbol or SYMBOL}")
    log(f"  交易合约:   {sym}")
    log(f"  日线:       通道方向判断 + classify_trend兜底")
    log(f"  信号级别:   1H修正通道破位检测")
    log(f"  操作级别:   15min反靠确认入场")
    log(f"  止损:       前高/前低(结构位) + {HARD_STOP_PCT}%硬止损")
    log(f"  回测区间:   {sd} ~ {ed}")

    api = TqApi(
        backtest=TqBacktest(start_dt=sd, end_dt=ed),
        auth=TqAuth("charon123456", "zn199608")
    )

    # 订阅K线 (不需要周线)
    kl_daily = api.get_kline_serial(sym, DAILY_PERIOD, KLINE_COUNT)
    kl_1h    = api.get_kline_serial(sym, SIGNAL_PERIOD, KLINE_COUNT)
    kl_15m   = api.get_kline_serial(sym, ENTRY_PERIOD, KLINE_COUNT)

    account    = api.get_account()
    quote      = api.get_quote(sym)
    target_pos = TargetPosTask(api, sym)

    api.wait_update()

    init_balance = float(account.balance)
    log(f"  初始权益:   {init_balance:,.2f}")
    log(f"  仓位比例:   {POS_RISK_RATIO*100:.0f}% 权益/每笔")
    log("=" * 60)
    emit({'type': 'init', 'balance': round(init_balance, 2)})

    # ---- 策略状态 ----
    direction    = 0        # 持仓方向: 1=多, -1=空, 0=空仓
    entry_price  = 0.0
    entry_name   = ""
    stop_price   = 0.0      # 结构止损位(前高/前低)

    cur_lots     = 0
    hold_bars    = 0
    reduced      = False    # 是否已减仓
    cooldown     = 0

    # 信号状态
    pending_signal     = 0
    pending_stop_price = 0.0
    pending_name       = ""
    pending_expire     = 0
    last_signal_key    = ""   # 防重复信号

    trade_log  = []
    all_trades = []
    last_daily_dir = 0
    confirmed_dir  = 0     # 惯性方向: 一旦确认, 需EMA反向才归零

    def close_position(exit_type, cur_price):
        nonlocal direction, entry_price, entry_name, stop_price
        nonlocal cooldown, hold_bars, cur_lots
        nonlocal reduced, pending_signal, last_signal_key

        pnl = (cur_price - entry_price) / entry_price * 100 * direction
        remaining = cur_lots

        target_pos.set_target_volume(0)
        tag = '多' if direction > 0 else '空'
        msg = (f"  [平{tag}] {exit_type} | {entry_price:.1f}->{cur_price:.1f} | "
               f"{remaining}手 | 盈亏:{pnl:+.2f}% | [{entry_name}]")
        log(msg)

        trade_log.append((exit_type, direction, entry_price, cur_price,
                          pnl, entry_name, remaining, float(account.balance)))
        all_trades.append({
            '时间': bar_time(), '操作': '平仓', '方向': tag,
            '信号': entry_name, '手数': remaining,
            '价格': round(cur_price, 2), '盈亏%': round(pnl, 2),
            '说明': f"{exit_type} | {remaining}手",
            '当前持仓': 0,
        })
        emit({
            'type': 'trade_close', 'exit_type': exit_type,
            'dir': direction, 'entry': round(entry_price, 1),
            'exit': round(cur_price, 1), 'pnl': round(pnl, 2),
            'signal': entry_name,
            'lots': remaining, 'open_lots': cur_lots,
            'cur_pos': 0, 'time': bar_time(),
        })

        direction = 0; entry_price = 0; entry_name = ""
        stop_price = 0; cooldown = COOLDOWN_BARS; hold_bars = 0
        cur_lots = 0; reduced = False; pending_signal = 0
        last_signal_key = ""

    def reduce_position(reason, cur_price):
        nonlocal cur_lots, reduced
        reduce_lots = max(1, cur_lots // 2)
        remaining = cur_lots - reduce_lots
        cur_lots = remaining

        vol = remaining if direction > 0 else -remaining
        target_pos.set_target_volume(vol)
        reduced = True

        pnl = (cur_price - entry_price) / entry_price * 100 * direction
        tag = '多' if direction > 0 else '空'
        msg = (f"  [减{tag}] {reason} | {entry_price:.1f}->{cur_price:.1f} | "
               f"平{reduce_lots}手 剩{remaining}手 | 盈亏:{pnl:+.2f}% | [{entry_name}]")
        log(msg)

        all_trades.append({
            '时间': bar_time(), '操作': '减仓', '方向': tag,
            '信号': entry_name, '手数': reduce_lots,
            '价格': round(cur_price, 2), '盈亏%': round(pnl, 2),
            '说明': f"{reason} | 平{reduce_lots}手 剩{remaining}手",
            '当前持仓': remaining,
        })
        emit({
            'type': 'trade_close', 'exit_type': reason,
            'dir': direction, 'entry': round(entry_price, 1),
            'exit': round(cur_price, 1), 'pnl': round(pnl, 2),
            'signal': entry_name,
            'lots': reduce_lots, 'open_lots': cur_lots,
            'cur_pos': remaining, 'time': bar_time(),
        })

    try:
        while True:
            if stop_flag and stop_flag():
                log("  用户手动停止")
                break

            api.wait_update()

            if not api.is_changing(kl_15m.iloc[-1], "datetime"):
                continue

            if cooldown > 0:
                cooldown -= 1
                continue

            price = float(kl_15m['close'].iloc[-1])
            trend_map = {1: '↑多', -1: '↓空', 0: '→观望'}

            # ======== 第1步: 日线通道方向 ========
            daily_result = analyze(kl_daily, MIN_BI_BARS, 30)
            daily_dir, has_counter_div, daily_desc = get_daily_channel_direction(daily_result)

            # 方向惯性: 一旦确认方向, 只要EMA不反向就维持
            if daily_dir == 0 and confirmed_dir != 0:
                ema_t = daily_result.get('ema_trend', 0)
                if ema_t != -confirmed_dir:  # EMA没有明确反向
                    daily_dir = confirmed_dir
                    daily_desc += "(惯性)"
            if daily_dir != 0:
                confirmed_dir = daily_dir
            elif daily_dir == 0:
                confirmed_dir = 0  # EMA反向, 清除惯性

            if daily_dir != last_daily_dir:
                log(f"  [日线方向] {trend_map.get(last_daily_dir, '?')}->"
                    f"{trend_map[daily_dir]} | {daily_desc}"
                    f" | 反向背驰:{'是' if has_counter_div else '否'}"
                    f" | 价格:{price:.1f} | {bar_time()}")
                last_daily_dir = daily_dir

            # ======== 第2步: 持仓管理 ========
            if direction != 0:
                hold_bars += 1
                pnl_pct = (price - entry_price) / entry_price * 100 * direction

                # ① 硬止损 5%
                if pnl_pct <= -HARD_STOP_PCT:
                    close_position('硬止损', price)
                    continue

                # ② 前高/前低止损
                if hold_bars >= MIN_HOLD_BARS and stop_price > 0:
                    if direction < 0 and price > stop_price:
                        close_position('前高止损', price)
                        continue
                    elif direction > 0 and price < stop_price:
                        close_position('前低止损', price)
                        continue

                # ③ 日线反向背驰 → 减仓一半(仅一次)
                # 直接检查背驰, 不依赖 has_counter_div (那个只对通道信号生效)
                if not reduced:
                    d_top_div = daily_result.get('top_div', False)
                    d_bot_div = daily_result.get('bot_div', False)
                    div_reduce = (direction == -1 and d_bot_div) or \
                                 (direction == 1 and d_top_div)
                    if div_reduce:
                        reduce_position('日线反向背驰', price)

                # ④ 1H结构反转 → 全平
                if hold_bars >= MIN_HOLD_BARS:
                    r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                    if check_1h_structural_reversal(r1h, direction):
                        close_position('1H结构反转', price)
                        continue

            # ======== 第3步: 1H修正通道破位/趋势共振信号检测 ========
            if direction == 0 and pending_signal == 0:
                if daily_dir != 0 and not has_counter_div:
                    r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                    sig, sp, desc = detect_correction_channel_break(r1h, daily_dir)
                    if sig != 0:
                        # 用最后一笔的索引+方向做去重key
                        sk = f"{r1h['strokes'][-1][0]}_{sig}" if r1h['strokes'] else ""
                        if sk != last_signal_key:
                            last_signal_key = sk
                            pending_signal = sig
                            pending_stop_price = sp
                            pending_name = desc
                            pending_expire = SIGNAL_EXPIRE
                            log(f"  ... 1H信号: {desc} | 日线:{trend_map[daily_dir]}"
                                f" | 等待15min反靠确认...")

            # ======== 第4步: 15min反靠确认入场 ========
            if direction == 0 and pending_signal != 0:
                r15 = analyze(kl_15m, MIN_BI_BARS_15, 15)
                if confirm_entry_15m(r15, pending_signal, pending_stop_price):
                    margin = quote.margin if quote.margin > 0 else price * 10 * 0.1
                    cur_lots = max(1, int(account.balance * POS_RISK_RATIO / margin))

                    stop_price = pending_stop_price
                    vol = cur_lots if pending_signal > 0 else -cur_lots
                    target_pos.set_target_volume(vol)

                    direction = pending_signal
                    entry_price = price
                    entry_name = pending_name
                    hold_bars = 0

                    tag = '>> 做多' if direction > 0 else '<< 做空'
                    log(f"  {tag} {cur_lots}手 | "
                        f"15min反靠确认 | 日线:{trend_map[daily_dir]} | "
                        f"价格:{price:.1f} | 止损:{stop_price:.1f} | "
                        f"权益:{account.balance:,.0f} | 保证金/手:{margin:,.0f}")
                    emit({
                        'type': 'trade_open', 'dir': direction,
                        'price': round(price, 1), 'signal': entry_name,
                        'trend': trend_map[daily_dir],
                        'lots': cur_lots, 'cur_pos': cur_lots, 'time': bar_time(),
                    })
                    all_trades.append({
                        '时间': bar_time(), '操作': '开仓',
                        '方向': '多' if direction > 0 else '空',
                        '信号': entry_name, '手数': cur_lots,
                        '价格': round(price, 2), '盈亏%': None,
                        '说明': f"日线:{trend_map[daily_dir]} | 止损:{stop_price:.1f}",
                        '当前持仓': cur_lots,
                    })
                    pending_signal = 0
                else:
                    pending_expire -= 1
                    if pending_expire <= 0:
                        log(f"  ... 信号过期: {pending_name}")
                        pending_signal = 0

    except BacktestFinished:
        log("\n  回测完成!")
    except KeyboardInterrupt:
        log("\n  用户中断")
    finally:
        # 回测结束时强制平掉未了结持仓
        if direction != 0:
            last_price = float(kl_15m['close'].iloc[-1])
            close_position('回测结束', last_price)

        # ================================================================
        #                      回测统计
        # ================================================================
        stats = {}
        log("\n" + "=" * 60)
        log("              回测结果统计")
        log("=" * 60)

        if trade_log:
            wins   = [t for t in trade_log if t[4] > 0]
            losses = [t for t in trade_log if t[4] <= 0]
            total  = len(trade_log)
            win_count  = len(wins)
            loss_count = len(losses)
            win_rate = win_count / total * 100 if total > 0 else 0

            avg_win      = np.mean([t[4] for t in wins]) if wins else 0
            avg_loss     = np.mean([t[4] for t in losses]) if losses else 0
            profit_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0

            total_pnl = (float(account.balance) - init_balance) / init_balance * 100

            equity_curve = [0]
            max_dd = 0; peak_equity = 0
            for t in trade_log:
                eq = (t[7] - init_balance) / init_balance * 100
                equity_curve.append(round(eq, 2))
                if eq > peak_equity:
                    peak_equity = eq
                dd = peak_equity - eq
                if dd > max_dd:
                    max_dd = dd

            stats = {
                'total': total, 'wins': win_count, 'losses': loss_count,
                'win_rate': round(win_rate, 1),
                'avg_win': round(float(avg_win), 2),
                'avg_loss': round(float(avg_loss), 2),
                'profit_ratio': round(profit_ratio, 2),
                'total_pnl': round(total_pnl, 2),
                'max_dd': round(max_dd, 2),
                'balance': round(float(account.balance), 2),
                'init_balance': round(init_balance, 2),
                'equity_curve': equity_curve,
            }

            log(f"  总交易次数:  {total}")
            log(f"  盈利次数:    {win_count}")
            log(f"  亏损次数:    {loss_count}")
            log(f"  胜率:        {win_rate:.1f}%")
            log(f"  平均盈利:    {avg_win:+.2f}%")
            log(f"  平均亏损:    {avg_loss:+.2f}%")
            log(f"  盈亏比:      {profit_ratio:.2f}")
            log(f"  累计收益:    {total_pnl:+.2f}%")
            log(f"  最大回撤:    {max_dd:.2f}%")

            exit_types = Counter(t[0] for t in trade_log)
            exit_stats = {}
            log("  平仓类型:")
            for k, v in exit_types.items():
                w = len([t for t in trade_log if t[0] == k and t[4] > 0])
                exit_stats[k] = {'count': v, 'wins': w}
                log(f"    {k}: {v}次 (盈{w}次)")
            stats['exit_stats'] = exit_stats
            stats['trade_pnls'] = [round(t[4], 2) for t in trade_log]

            signal_types = Counter(t[5] for t in trade_log)
            signal_stats = {}
            log("  信号类型:")
            for k, v in signal_types.items():
                w = len([t for t in trade_log if t[5] == k and t[4] > 0])
                sr = w / v * 100 if v > 0 else 0
                signal_stats[k] = {'count': v, 'wins': w, 'win_rate': round(sr, 1)}
                log(f"    {k}: {v}次 (胜率{sr:.0f}%)")
            stats['signal_stats'] = signal_stats
        else:
            log("  无交易记录")
            stats = {
                'total': 0, 'wins': 0, 'losses': 0, 'win_rate': 0,
                'avg_win': 0, 'avg_loss': 0, 'profit_ratio': 0,
                'total_pnl': 0, 'max_dd': 0,
                'balance': round(float(account.balance), 2),
                'init_balance': round(init_balance, 2),
                'equity_curve': [0],
            }

        log(f"\n  初始权益: {init_balance:,.2f}")
        log(f"  最终权益: {account.balance:,.2f}")
        pnl_abs = account.balance - init_balance
        pnl_pct_total = pnl_abs / init_balance * 100 if init_balance > 0 else 0
        log(f"  绝对收益: {pnl_abs:+,.2f} ({pnl_pct_total:+.2f}%)")
        log("=" * 60)

        emit({'type': 'stats', 'data': stats})
        emit({'type': 'complete'})

        # ---- 导出 Excel ----
        try:
            sym_tag = sym.replace('.', '_').replace('@', '')
            xlsx_name = (f"回测结果_{sym_tag}_{sd}_{ed}_"
                         f"{dt_cls.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
            xlsx_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    'results', STRATEGY_NAME)
            os.makedirs(xlsx_dir, exist_ok=True)
            xlsx_path = os.path.join(xlsx_dir, xlsx_name)

            with pd.ExcelWriter(xlsx_path, engine='openpyxl') as writer:
                if all_trades:
                    df_trades = pd.DataFrame(
                        all_trades,
                        columns=['时间', '操作', '方向', '信号', '手数',
                                 '价格', '盈亏%', '当前持仓', '说明'])
                    df_trades.index = range(1, len(df_trades) + 1)
                    df_trades.index.name = '#'
                    df_trades.to_excel(writer, sheet_name='交易记录')
                else:
                    pd.DataFrame({'提示': ['无交易记录']}).to_excel(
                        writer, sheet_name='交易记录', index=False)

                summary = {
                    '品种': [sym],
                    '策略': [STRATEGY_NAME],
                    '回测区间': [f"{sd} ~ {ed}"],
                    '初始权益': [round(init_balance, 2)],
                    '最终权益': [round(float(account.balance), 2)],
                    '绝对收益': [round(float(account.balance - init_balance), 2)],
                    '收益率%': [round(pnl_pct_total, 2)],
                    '总交易次数': [stats.get('total', 0)],
                    '盈利次数': [stats.get('wins', 0)],
                    '亏损次数': [stats.get('losses', 0)],
                    '胜率%': [stats.get('win_rate', 0)],
                    '平均盈利%': [stats.get('avg_win', 0)],
                    '平均亏损%': [stats.get('avg_loss', 0)],
                    '盈亏比': [stats.get('profit_ratio', 0)],
                    '累计收益%': [stats.get('total_pnl', 0)],
                    '最大回撤%': [stats.get('max_dd', 0)],
                }
                pd.DataFrame(summary).to_excel(writer, sheet_name='统计摘要',
                                               index=False)

                if trade_log:
                    close_records = []
                    for t in trade_log:
                        close_records.append({
                            '平仓类型': t[0],
                            '方向': '多' if t[1] > 0 else '空',
                            '开仓价': round(t[2], 2),
                            '平仓价': round(t[3], 2),
                            '盈亏%': round(t[4], 2),
                            '信号': t[5],
                        })
                    df_close = pd.DataFrame(close_records)
                    df_close.index = range(1, len(df_close) + 1)
                    df_close.index.name = '#'
                    df_close.to_excel(writer, sheet_name='平仓明细')

            log(f"\n  Excel已保存: {xlsx_path}")
            emit({'type': 'log', 'msg': f"  Excel已保存: {xlsx_path}"})
        except Exception as ex:
            log(f"  [Excel导出失败] {ex}")

        api.close()

    return stats, trade_log


# ================================================================
#                     控制台入口
# ================================================================

def main():
    stats, trade_log = run_backtest()
    print("\n  >> 回测结束 <<")


if __name__ == "__main__":
    main()
