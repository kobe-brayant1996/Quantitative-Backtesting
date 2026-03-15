"""
============================================================
  缠论「趋势回踩共振」回测策略
============================================================

一、策略原理
──────────
  核心理念 —— 以专业操盘手视角: 不预测, 只反应; 不追突破, 只接回踩

  与前两个策略的本质区别:
    - 突破反靠/通道趋势: 硬条件(全部满足才入场)
    - 本策略: 评分制(多维度打分, 总分够高就入场)
    → 容忍单维度缺失, 但要求整体共振度高

  融合大师交易智慧:
    - 利弗莫尔: "坐着不动赚大钱" → 浮盈跟踪止损, 让利润奔跑
    - 利弗莫尔: "绝不摊平亏损" → 金字塔加仓, 只加码盈利仓位
    - 威科夫:   "成交量验证价格" → 回踩缩量因子, 量价共振过滤

二、评分系统
────────────
  维度1: 趋势得分(满分5, 阈值≥3)
    T1 EMA20方向           +1
    T2 EMA20/60排列        +1
    T3 笔结构(HL/LH)       +1
    T4 趋势分类             +1
    T5 无反向背驰           +1 (有背驰: -2罚分)

  维度2: 回踩入场检测(满分5, 阈值≥2)
    P1 回踩到日线EMA20附近(≤3%)   +1
    P2 触及关键支撑/阻力          +1
    P3 1H动量转向(MACD柱翻转)     +1
    P4 1H笔结构确认              +1
    P5 回踩缩量(威科夫量价验证)    +1   ← NEW

  维度3: 15min入场确认
    做多: 底分型 + 后底不低于前底
    做空: 顶分型 + 后顶不高于前顶

  入场总条件:
    trend_score >= 3 AND pullback_score >= 2 AND confirm_15m = True

三、出场体系 (融合利弗莫尔)
────────────
  ① 硬止损 5%
  ② 结构止损: price穿越stop_price(回踩极值+0.5%buffer)
  ②b 保本止损: 浮盈≥1.5% → 止损提到入场价(利弗莫尔: 永不让盈利变亏损)
  ②c 跟踪止损: 浮盈≥3% → 止损跟随峰值回撤1.5%(利弗莫尔: 坐着不动)
  ③ 日线背驰: 反向背驰出现 → 减仓一半(仅一次)
  ④ 1H结构反转: 做空时HH+HL / 做多时LL+LH → 全平
  ⑤ 趋势得分塌方: trend_score降到0或方向翻转 → 全平

四、金字塔加仓 (利弗莫尔)
────────────
  条件: 浮盈≥1.5% + 新回踩信号(pullback_score≥2) + 仅加一次
  加仓量: 首仓的50%
  原则: 绝不摊平亏损, 只在盈利时加码

五、用法
────────
  控制台: python chan_pullback_resonance.py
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
STRATEGY_NAME = "趋势回踩共振"

SYMBOL     = "SHFE.rb2601"
START_DATE = date(2025, 3, 1)
END_DATE   = date(2025, 12, 30)

# 评分阈值
TREND_SCORE_MIN    = 3      # 趋势得分最低3分(满分5)
PULLBACK_SCORE_MIN = 2      # 回踩得分最低2分(满分4)

# 回踩检测参数
EMA20_NEAR_PCT  = 0.03      # 回踩到EMA20附近的容差(3%)
CENTER_NEAR_PCT = 0.02      # 接近中枢边沿的容差(2%)
STOP_BUFFER_PCT = 0.005     # 止损位额外缓冲(0.5%)

# 风控参数
HARD_STOP_PCT   = 5.0       # 硬止损%
POS_RISK_RATIO  = 0.2       # 仓位=权益20%
COOLDOWN_BARS   = 10        # 平仓冷却10根15min(2.5小时, 防同区间炒单)
MIN_HOLD_BARS   = 8         # 最少持有8根15min(2小时, 给趋势发展空间)
SIGNAL_EXPIRE   = 20        # 信号有效20根15min(回踩确认需更多时间)

# 防炒单参数
REENTRY_MIN_PCT   = 0.01    # 同方向再入场: 价格须偏离上次平仓价≥1%
MAX_DAILY_ENTRIES  = 2       # 每日最多开仓2次

# 威科夫成交量参数
VOL_RATIO_THRESH  = 0.7     # 回踩量/趋势量 < 70% 视为缩量(健康回踩)
VOL_RECENT_BARS   = 5       # 回踩期成交量取近5根1H
VOL_PRIOR_BARS    = 20      # 趋势期成交量取之前20根1H

# 利弗莫尔浮盈管理
TRAIL_BREAKEVEN_PCT = 1.5   # 浮盈≥1.5% → 止损提到保本
TRAIL_ACTIVATE_PCT  = 3.0   # 浮盈≥3.0% → 启动跟踪止损
TRAIL_OFFSET_PCT    = 1.5   # 跟踪止损: 距峰值回撤1.5%平仓

# 利弗莫尔金字塔加仓
PYRAMID_MIN_PROFIT  = 1.5   # 浮盈≥1.5%才允许加仓
PYRAMID_RATIO       = 0.5   # 加仓量 = 首仓的50%


# ================================================================
#                    维度1: 趋势得分
# ================================================================

def compute_trend_score(daily_result, kl_daily):
    """
    计算日线趋势得分(满分5, 阈值≥3)。

    T1: EMA20方向与趋势方向一致        +1
    T2: EMA20/60排列(多头/空头排列)     +1
    T3: 笔结构 HH+HL(多) 或 LH+LL(空) +1
    T4: 趋势分类与方向一致              +1
    T5: 无反向背驰                      +1 (有背驰: -2罚分)

    返回: (score, direction, desc)
    """
    ema_t = daily_result.get('ema_trend', 0)
    trend = daily_result.get('trend', 0)
    trend_name = daily_result.get('trend_name', '')
    top_div = daily_result.get('top_div', False)
    bot_div = daily_result.get('bot_div', False)
    strokes = daily_result.get('strokes', [])

    # --- 计算EMA60 ---
    closes = np.array(kl_daily['close'], dtype=float)
    valid = ~np.isnan(closes)
    closes = closes[valid]
    ema60_val = None
    ema20_val = None
    if len(closes) >= 60:
        ema20_arr = ema(closes, 20)
        ema60_arr = ema(closes, 60)
        ema20_val = ema20_arr[-1]
        ema60_val = ema60_arr[-1]

    # --- T3: 笔结构判断(放宽: 回踩场景只需底/顶单向确认) ---
    tops = [s for s in strokes[-12:] if s[1] == 'top']
    bots = [s for s in strokes[-12:] if s[1] == 'bot']
    stroke_bull = False  # HH+HL 或 HL(更高低 — 回踩上涨核心特征)
    stroke_bear = False  # LH+LL 或 LH(更低高 — 回踩下跌核心特征)
    if len(tops) >= 2 and len(bots) >= 2:
        # 完全确认: HH+HL 或 LH+LL
        stroke_bull = (tops[-1][2] > tops[-2][2] and bots[-1][2] > bots[-2][2])
        stroke_bear = (tops[-1][2] < tops[-2][2] and bots[-1][2] < bots[-2][2])
    # 放宽: 回踩场景只需底部结构(做多看HL) 或 顶部结构(做空看LH)
    if not stroke_bull and len(bots) >= 2 and bots[-1][2] > bots[-2][2]:
        stroke_bull = True
    if not stroke_bear and len(tops) >= 2 and tops[-1][2] < tops[-2][2]:
        stroke_bear = True

    # --- 方向判定: T1-T4中多数指向的方向 ---
    bull_votes = 0
    bear_votes = 0

    # T1
    if ema_t == 1:
        bull_votes += 1
    elif ema_t == -1:
        bear_votes += 1

    # T2
    if ema20_val is not None and ema60_val is not None:
        if ema20_val > ema60_val:
            bull_votes += 1
        elif ema20_val < ema60_val:
            bear_votes += 1

    # T3
    if stroke_bull:
        bull_votes += 1
    elif stroke_bear:
        bear_votes += 1

    # T4
    if trend > 0:
        bull_votes += 1
    elif trend < 0:
        bear_votes += 1

    if bull_votes > bear_votes:
        direction = 1
    elif bear_votes > bull_votes:
        direction = -1
    else:
        direction = 0

    # --- 评分 ---
    score = 0
    details = []

    # T1: EMA20方向
    if (direction == 1 and ema_t == 1) or (direction == -1 and ema_t == -1):
        score += 1
        details.append("T1:EMA20✓")
    else:
        details.append("T1:EMA20✗")

    # T2: EMA20/60排列
    if ema20_val is not None and ema60_val is not None:
        if (direction == 1 and ema20_val > ema60_val) or \
           (direction == -1 and ema20_val < ema60_val):
            score += 1
            details.append("T2:排列✓")
        else:
            details.append("T2:排列✗")
    else:
        details.append("T2:数据不足")

    # T3: 笔结构
    if (direction == 1 and stroke_bull) or (direction == -1 and stroke_bear):
        score += 1
        details.append("T3:笔结构✓")
    else:
        details.append("T3:笔结构✗")

    # T4: 趋势分类
    if (direction == 1 and trend > 0) or (direction == -1 and trend < 0):
        score += 1
        details.append(f"T4:{trend_name}✓")
    else:
        details.append(f"T4:{trend_name}✗")

    # T5: 无反向背驰
    if direction == 1:
        if top_div:
            score -= 2
            details.append("T5:顶背驰-2!")
        else:
            score += 1
            details.append("T5:无顶背驰✓")
    elif direction == -1:
        if bot_div:
            score -= 2
            details.append("T5:底背驰-2!")
        else:
            score += 1
            details.append("T5:无底背驰✓")
    else:
        details.append("T5:无方向")

    desc = f"趋势{score}分({'多' if direction > 0 else '空' if direction < 0 else '无'}) [{' '.join(details)}]"
    return score, direction, desc


# ================================================================
#                    维度2: 回踩入场检测
# ================================================================

def detect_pullback_entry(result_1h, kl_daily, kl_1h, trend_dir, trend_score):
    """
    回踩入场评分(满分4, 阈值≥2)。

    P1: 回踩到日线EMA20附近(≤3%)     +1
    P2: 触及关键支撑/阻力             +1
    P3: 1H动量转向(MACD柱翻转)        +1
    P4: 1H笔结构确认                  +1

    止损位: 回踩极值点(做多用1H最低底, 做空用1H最高顶) + 0.5%缓冲

    返回: (signal, stop_price, pullback_score, desc)
    """
    strokes_1h = result_1h.get('strokes', [])
    if len(strokes_1h) < 4:
        return 0, 0.0, 0, ""

    tops_1h = [s for s in strokes_1h[-10:] if s[1] == 'top']
    bots_1h = [s for s in strokes_1h[-10:] if s[1] == 'bot']

    if len(tops_1h) < 2 or len(bots_1h) < 2:
        return 0, 0.0, 0, ""

    # 当前价格
    closes_1h = np.array(kl_1h['close'], dtype=float)
    valid_1h = ~np.isnan(closes_1h)
    closes_1h = closes_1h[valid_1h]
    if len(closes_1h) == 0:
        return 0, 0.0, 0, ""
    price = float(closes_1h[-1])

    # 日线EMA20
    closes_d = np.array(kl_daily['close'], dtype=float)
    valid_d = ~np.isnan(closes_d)
    closes_d = closes_d[valid_d]
    if len(closes_d) < 20:
        return 0, 0.0, 0, ""
    ema20_d = float(ema(closes_d, 20)[-1])

    # 日线中枢 (从daily_result)
    daily_result = analyze(kl_daily, MIN_BI_BARS, 30)
    centers_d = daily_result.get('centers', [])

    # 1H MACD
    if len(closes_1h) >= 30:
        _, _, macd_1h = calc_macd(closes_1h)
    else:
        macd_1h = np.array([0.0])

    pullback_score = 0
    details = []

    # --- P1: 回踩到日线EMA20附近 ---
    if ema20_d > 0:
        dist_pct = abs(price - ema20_d) / ema20_d
        if dist_pct <= EMA20_NEAR_PCT:
            pullback_score += 1
            details.append(f"P1:EMA20近{dist_pct*100:.1f}%✓")
        else:
            details.append(f"P1:EMA20远{dist_pct*100:.1f}%✗")
    else:
        details.append("P1:EMA20无效")

    # --- P2: 触及关键支撑/阻力 ---
    near_key_level = False
    # 检查日线中枢边沿
    if centers_d:
        last_center = centers_d[-1]
        zg = last_center['zg']
        zd = last_center['zd']
        if trend_dir == 1:
            # 做多: 价格接近中枢上沿ZG(支撑) 或 中枢下沿ZD
            if zg > 0 and abs(price - zg) / zg <= CENTER_NEAR_PCT:
                near_key_level = True
            elif zd > 0 and abs(price - zd) / zd <= CENTER_NEAR_PCT:
                near_key_level = True
        elif trend_dir == -1:
            # 做空: 价格接近中枢下沿ZD(阻力) 或 中枢上沿ZG
            if zd > 0 and abs(price - zd) / zd <= CENTER_NEAR_PCT:
                near_key_level = True
            elif zg > 0 and abs(price - zg) / zg <= CENTER_NEAR_PCT:
                near_key_level = True

    # 检查1H前笔端点
    if not near_key_level:
        if trend_dir == 1 and len(bots_1h) >= 2:
            # 做多: 前低作支撑
            prev_bot = bots_1h[-2][2]
            if prev_bot > 0 and abs(price - prev_bot) / prev_bot <= CENTER_NEAR_PCT:
                near_key_level = True
        elif trend_dir == -1 and len(tops_1h) >= 2:
            # 做空: 前高作阻力
            prev_top = tops_1h[-2][2]
            if prev_top > 0 and abs(price - prev_top) / prev_top <= CENTER_NEAR_PCT:
                near_key_level = True

    if near_key_level:
        pullback_score += 1
        details.append("P2:关键位✓")
    else:
        details.append("P2:关键位✗")

    # --- P3: 1H动量转向 ---
    momentum_turn = False
    if len(macd_1h) >= 3:
        m1, m2, m3 = float(macd_1h[-3]), float(macd_1h[-2]), float(macd_1h[-1])
        if trend_dir == 1:
            # 做多: MACD柱从负转正, 或负柱缩小后翻正
            if (m2 < 0 and m3 > m2) or (m1 < m2 and m3 > m2):
                momentum_turn = True
        elif trend_dir == -1:
            # 做空: MACD柱从正转负, 或正柱缩小后翻负
            if (m2 > 0 and m3 < m2) or (m1 > m2 and m3 < m2):
                momentum_turn = True

    if momentum_turn:
        pullback_score += 1
        details.append("P3:动量转向✓")
    else:
        details.append("P3:动量转向✗")

    # --- P4: 1H笔结构确认 ---
    structure_ok = False
    if trend_dir == 1 and len(bots_1h) >= 2:
        # 做多: 1H出现更高低(bots[-1] > bots[-2])
        if bots_1h[-1][2] > bots_1h[-2][2]:
            structure_ok = True
    elif trend_dir == -1 and len(tops_1h) >= 2:
        # 做空: 1H出现更低高(tops[-1] < tops[-2])
        if tops_1h[-1][2] < tops_1h[-2][2]:
            structure_ok = True

    if structure_ok:
        pullback_score += 1
        details.append("P4:笔结构✓")
    else:
        details.append("P4:笔结构✗")

    # --- P5: 回踩缩量 (威科夫量价验证) ---
    # 健康回踩: 回调期间成交量萎缩, 说明抛压/买压耗尽
    volumes_1h = np.array(kl_1h['volume'], dtype=float)
    valid_v = ~np.isnan(volumes_1h)
    volumes_1h = volumes_1h[valid_v]
    if len(volumes_1h) >= VOL_RECENT_BARS + VOL_PRIOR_BARS:
        recent_vol = np.mean(volumes_1h[-VOL_RECENT_BARS:])
        prior_vol = np.mean(volumes_1h[-(VOL_RECENT_BARS + VOL_PRIOR_BARS):-VOL_RECENT_BARS])
        if prior_vol > 0:
            vol_ratio = recent_vol / prior_vol
            if vol_ratio < VOL_RATIO_THRESH:
                pullback_score += 1
                details.append(f"P5:缩量{vol_ratio:.2f}✓")
            else:
                details.append(f"P5:量比{vol_ratio:.2f}✗")
        else:
            details.append("P5:量为零")
    else:
        details.append("P5:量数据不足")

    # --- 止损位 ---
    if trend_dir == 1:
        stop_price = bots_1h[-1][2] * (1 - STOP_BUFFER_PCT)
    else:
        stop_price = tops_1h[-1][2] * (1 + STOP_BUFFER_PCT)

    # --- 判断是否达标 ---
    if pullback_score >= PULLBACK_SCORE_MIN:
        signal = trend_dir
    else:
        signal = 0

    desc = (f"回踩{pullback_score}分 [{' '.join(details)}] "
            f"止损:{stop_price:.1f}")
    return signal, stop_price, pullback_score, desc


# ================================================================
#                    维度3: 15min入场确认
# ================================================================

def confirm_15m_entry(result_15m, signal_dir):
    """
    15min入场确认。

    做多: 最后一笔是底分型 + 后底不低于前底
    做空: 最后一笔是顶分型 + 后顶不高于前顶

    返回: bool
    """
    strokes = result_15m.get('strokes', [])
    if len(strokes) < 2:
        return False

    last = strokes[-1]

    if signal_dir > 0:
        # 做多: 最后一笔是底分型
        if last[1] != 'bot':
            return False
        # 后底不低于前底
        recent_bots = [s for s in strokes[-6:] if s[1] == 'bot']
        if len(recent_bots) >= 2 and recent_bots[-1][2] < recent_bots[-2][2]:
            return False
        return True

    elif signal_dir < 0:
        # 做空: 最后一笔是顶分型
        if last[1] != 'top':
            return False
        # 后顶不高于前顶
        recent_tops = [s for s in strokes[-6:] if s[1] == 'top']
        if len(recent_tops) >= 2 and recent_tops[-1][2] > recent_tops[-2][2]:
            return False
        return True

    return False


# ================================================================
#                    出场逻辑
# ================================================================

def check_1h_structural_reversal(result_1h, hold_dir):
    """
    1H结构反转 — 全平条件。

    做空持仓: tops[-1] > tops[-2](更高高) AND bots[-1] > bots[-2](更高低) → True
    做多持仓: bots[-1] < bots[-2](更低低) AND tops[-1] < tops[-2](更低高) → True
    """
    strokes = result_1h.get('strokes', [])
    if len(strokes) < 6:
        return False

    tops = [s for s in strokes[-8:] if s[1] == 'top']
    bots = [s for s in strokes[-8:] if s[1] == 'bot']

    if len(tops) < 2 or len(bots) < 2:
        return False

    if hold_dir < 0:
        if tops[-1][2] > tops[-2][2] and bots[-1][2] > bots[-2][2]:
            return True
    elif hold_dir > 0:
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
    log("  缠论「趋势回踩共振」回测策略")
    log("=" * 60)
    log(f"  品种:       {symbol or SYMBOL}")
    log(f"  交易合约:   {sym}")
    log(f"  日线:       5因子评分定方向(满分5, 阈值≥{TREND_SCORE_MIN})")
    log(f"  信号级别:   1H回踩到关键位+动量转向(满分4, 阈值≥{PULLBACK_SCORE_MIN})")
    log(f"  操作级别:   15min分型确认入场")
    log(f"  止损:       回踩极值+{STOP_BUFFER_PCT*100:.1f}%缓冲 + {HARD_STOP_PCT}%硬止损")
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
    stop_price   = 0.0      # 结构止损位

    cur_lots     = 0
    init_lots    = 0        # 首仓手数(加仓参考)
    hold_bars    = 0
    reduced      = False
    cooldown     = 0

    # 利弗莫尔浮盈管理
    peak_price   = 0.0      # 持仓期间最有利价格(跟踪止损用)
    added_once   = False    # 是否已加仓(金字塔仅加一次)

    # 信号状态
    pending_signal     = 0
    pending_stop_price = 0.0
    pending_name       = ""
    pending_expire     = 0
    last_signal_key    = ""

    # 入场评分记录
    entry_trend_score    = 0
    entry_pullback_score = 0

    trade_log        = []
    all_trades       = []
    last_trend_dir   = 0

    # 防炒单状态
    last_exit_price    = 0.0    # 上次平仓价
    last_exit_dir      = 0      # 上次平仓方向
    daily_entry_count  = 0      # 当日开仓次数
    last_trade_date    = ""     # 上次交易日期

    def close_position(exit_type, cur_price):
        nonlocal direction, entry_price, entry_name, stop_price
        nonlocal cooldown, hold_bars, cur_lots, init_lots
        nonlocal reduced, pending_signal, last_signal_key
        nonlocal entry_trend_score, entry_pullback_score
        nonlocal last_exit_price, last_exit_dir
        nonlocal peak_price, added_once

        pnl = (cur_price - entry_price) / entry_price * 100 * direction
        remaining = cur_lots

        target_pos.set_target_volume(0)
        tag = '多' if direction > 0 else '空'
        total_score = entry_trend_score + entry_pullback_score
        msg = (f"  [平{tag}] {exit_type} | {entry_price:.1f}->{cur_price:.1f} | "
               f"{remaining}手 | 盈亏:{pnl:+.2f}% | "
               f"入场评分:{total_score}(趋势{entry_trend_score}+回踩{entry_pullback_score}) | "
               f"[{entry_name}]")
        log(msg)

        trade_log.append((exit_type, direction, entry_price, cur_price,
                          pnl, entry_name, remaining, float(account.balance)))
        all_trades.append({
            '时间': bar_time(), '操作': '平仓', '方向': tag,
            '信号': entry_name, '手数': remaining,
            '价格': round(cur_price, 2), '盈亏%': round(pnl, 2),
            '说明': f"{exit_type} | {remaining}手",
            '当前持仓': 0,
            '趋势得分': entry_trend_score,
            '回踩得分': entry_pullback_score,
            '总分': entry_trend_score + entry_pullback_score,
        })
        emit({
            'type': 'trade_close', 'exit_type': exit_type,
            'dir': direction, 'entry': round(entry_price, 1),
            'exit': round(cur_price, 1), 'pnl': round(pnl, 2),
            'signal': entry_name,
            'lots': remaining, 'open_lots': cur_lots,
            'cur_pos': 0, 'time': bar_time(),
        })

        # 记录平仓信息(防重入用)
        last_exit_price = cur_price
        last_exit_dir = direction

        direction = 0; entry_price = 0; entry_name = ""
        stop_price = 0; cooldown = COOLDOWN_BARS; hold_bars = 0
        cur_lots = 0; init_lots = 0; reduced = False; pending_signal = 0
        last_signal_key = ""
        entry_trend_score = 0; entry_pullback_score = 0
        peak_price = 0; added_once = False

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
            '趋势得分': entry_trend_score,
            '回踩得分': entry_pullback_score,
            '总分': entry_trend_score + entry_pullback_score,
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

            # ======== 第1步: 计算日线趋势得分 ========
            daily_result = analyze(kl_daily, MIN_BI_BARS, 30)
            trend_score, trend_dir, trend_desc = compute_trend_score(
                daily_result, kl_daily)

            if trend_dir != last_trend_dir:
                log(f"  [趋势评分] {trend_map.get(last_trend_dir, '?')}->"
                    f"{trend_map[trend_dir]} | {trend_desc}"
                    f" | 价格:{price:.1f} | {bar_time()}")
                last_trend_dir = trend_dir

            # ======== 第2步: 持仓管理 ========
            if direction != 0:
                hold_bars += 1
                pnl_pct = (price - entry_price) / entry_price * 100 * direction

                # 更新峰值价格(利弗莫尔跟踪止损用)
                if direction > 0:
                    if price > peak_price:
                        peak_price = price
                elif direction < 0:
                    if peak_price == 0 or price < peak_price:
                        peak_price = price

                # ① 硬止损 5%
                if pnl_pct <= -HARD_STOP_PCT:
                    close_position('硬止损', price)
                    continue

                # ② 结构止损: price穿越stop_price
                if hold_bars >= MIN_HOLD_BARS and stop_price > 0:
                    if direction < 0 and price > stop_price:
                        close_position('结构止损(前高)', price)
                        continue
                    elif direction > 0 and price < stop_price:
                        close_position('结构止损(前低)', price)
                        continue

                # ②b 利弗莫尔保本止损: 浮盈≥1.5%后回落到入场价
                if hold_bars >= MIN_HOLD_BARS and pnl_pct < 0:
                    peak_pnl = abs(peak_price - entry_price) / entry_price * 100
                    if peak_pnl >= TRAIL_BREAKEVEN_PCT:
                        close_position(f'保本止损(曾盈{peak_pnl:.1f}%)', price)
                        continue

                # ②c 利弗莫尔跟踪止损: 峰值浮盈曾≥3%后从峰值回撤1.5%
                if hold_bars >= MIN_HOLD_BARS:
                    peak_pnl = abs(peak_price - entry_price) / entry_price * 100
                    if peak_pnl >= TRAIL_ACTIVATE_PCT:
                        if direction > 0:
                            trail_stop = peak_price * (1 - TRAIL_OFFSET_PCT / 100)
                            if price < trail_stop:
                                close_position(
                                    f'跟踪止损(峰{peak_price:.1f},回撤{TRAIL_OFFSET_PCT}%)',
                                    price)
                                continue
                        elif direction < 0:
                            trail_stop = peak_price * (1 + TRAIL_OFFSET_PCT / 100)
                            if price > trail_stop:
                                close_position(
                                    f'跟踪止损(峰{peak_price:.1f},回撤{TRAIL_OFFSET_PCT}%)',
                                    price)
                                continue

                # ③ 日线背驰 → 减仓一半(仅一次)
                if not reduced:
                    d_top_div = daily_result.get('top_div', False)
                    d_bot_div = daily_result.get('bot_div', False)
                    div_reduce = (direction == 1 and d_top_div) or \
                                 (direction == -1 and d_bot_div)
                    if div_reduce:
                        reduce_position('日线反向背驰', price)

                # ④ 1H结构反转 → 全平
                if hold_bars >= MIN_HOLD_BARS:
                    r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                    if check_1h_structural_reversal(r1h, direction):
                        close_position('1H结构反转', price)
                        continue

                # ⑤ 趋势得分塌方 → 全平(本策略特色)
                if hold_bars >= MIN_HOLD_BARS:
                    if trend_score <= 0 or (trend_dir != 0 and trend_dir != direction):
                        close_position(
                            f'趋势得分塌方({trend_score}分,方向{trend_map[trend_dir]})',
                            price)
                        continue

                # ⑥ 利弗莫尔金字塔加仓: 盈利≥1.5%且有新回踩信号时加仓
                if not added_once and init_lots > 0:
                    unrealized = (price - entry_price) / entry_price * 100 * direction
                    if unrealized >= PYRAMID_MIN_PROFIT:
                        if trend_score >= TREND_SCORE_MIN and trend_dir == direction:
                            r1h_add = analyze(kl_1h, MIN_BI_BARS, 30)
                            sig_a, sp_a, pb_a, desc_a = detect_pullback_entry(
                                r1h_add, kl_daily, kl_1h, trend_dir, trend_score)
                            if sig_a == direction and pb_a >= PULLBACK_SCORE_MIN:
                                add_lots = max(1, int(init_lots * PYRAMID_RATIO))
                                cur_lots += add_lots
                                vol = cur_lots if direction > 0 else -cur_lots
                                target_pos.set_target_volume(vol)
                                added_once = True

                                # 更新止损到新回踩极值
                                fresh_s = r1h_add.get('strokes', [])
                                f_bots = [s for s in fresh_s[-10:] if s[1] == 'bot']
                                f_tops = [s for s in fresh_s[-10:] if s[1] == 'top']
                                if direction > 0 and len(f_bots) >= 1:
                                    stop_price = f_bots[-1][2] * (1 - STOP_BUFFER_PCT)
                                elif direction < 0 and len(f_tops) >= 1:
                                    stop_price = f_tops[-1][2] * (1 + STOP_BUFFER_PCT)

                                tag = '多' if direction > 0 else '空'
                                log(f"  [加{tag}] 金字塔 | 浮盈:{unrealized:.1f}% | "
                                    f"+{add_lots}手(总{cur_lots}手) | "
                                    f"{desc_a} | 新止损:{stop_price:.1f}")
                                all_trades.append({
                                    '时间': bar_time(), '操作': '加仓', '方向': tag,
                                    '信号': f"金字塔:{desc_a}", '手数': add_lots,
                                    '价格': round(price, 2), '盈亏%': round(unrealized, 2),
                                    '说明': f"浮盈{unrealized:.1f}% | +{add_lots}手(总{cur_lots}手)",
                                    '当前持仓': cur_lots,
                                    '趋势得分': entry_trend_score,
                                    '回踩得分': pb_a,
                                    '总分': entry_trend_score + pb_a,
                                })

            # ======== 第3步: 回踩信号检测 ========
            if direction == 0 and pending_signal == 0:
                # 防炒单: 每日交易上限
                cur_date = bar_time()[:10]
                if cur_date != last_trade_date:
                    daily_entry_count = 0
                    last_trade_date = cur_date

                # 防炒单: 同方向再入场需价格偏离≥1%
                reentry_blocked = False
                if last_exit_dir != 0 and last_exit_price > 0:
                    if trend_dir == last_exit_dir:
                        price_dev = abs(price - last_exit_price) / last_exit_price
                        if price_dev < REENTRY_MIN_PCT:
                            reentry_blocked = True

                if daily_entry_count >= MAX_DAILY_ENTRIES:
                    pass  # 今日已达开仓上限
                elif reentry_blocked:
                    pass  # 同方向价格偏离不足, 跳过
                elif trend_score >= TREND_SCORE_MIN and trend_dir != 0:
                    r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                    sig, sp, pb_score, pb_desc = detect_pullback_entry(
                        r1h, kl_daily, kl_1h, trend_dir, trend_score)
                    if sig != 0 and pb_score >= PULLBACK_SCORE_MIN:
                        # 去重key
                        sk = f"{r1h['strokes'][-1][0]}_{sig}" if r1h['strokes'] else ""
                        if sk != last_signal_key:
                            last_signal_key = sk
                            pending_signal = sig
                            pending_stop_price = sp
                            pending_name = (
                                f"{trend_desc} | {pb_desc}")
                            pending_expire = SIGNAL_EXPIRE
                            # 暂存评分
                            entry_trend_score = trend_score
                            entry_pullback_score = pb_score
                            total = trend_score + pb_score
                            log(f"  ... 回踩信号: {pb_desc} | "
                                f"总分:{total}(趋势{trend_score}+回踩{pb_score}) | "
                                f"日线:{trend_map[trend_dir]} | "
                                f"等待15min确认...")

            # ======== 第4步: 15min确认入场 ========
            if direction == 0 and pending_signal != 0:
                r15 = analyze(kl_15m, MIN_BI_BARS_15, 15)
                if confirm_15m_entry(r15, pending_signal):
                    # 重算止损: 从最新1H结构获取, 避免用过时的pending_stop_price
                    r1h_fresh = analyze(kl_1h, MIN_BI_BARS, 30)
                    fresh_strokes = r1h_fresh.get('strokes', [])
                    fresh_tops = [s for s in fresh_strokes[-10:] if s[1] == 'top']
                    fresh_bots = [s for s in fresh_strokes[-10:] if s[1] == 'bot']
                    if pending_signal > 0 and len(fresh_bots) >= 1:
                        stop_price = fresh_bots[-1][2] * (1 - STOP_BUFFER_PCT)
                    elif pending_signal < 0 and len(fresh_tops) >= 1:
                        stop_price = fresh_tops[-1][2] * (1 + STOP_BUFFER_PCT)
                    else:
                        stop_price = pending_stop_price  # fallback

                    # 安全检查: 做多止损不能≥入场价, 做空止损不能≤入场价
                    if pending_signal > 0 and stop_price >= price:
                        stop_price = price * (1 - STOP_BUFFER_PCT)
                    elif pending_signal < 0 and stop_price <= price:
                        stop_price = price * (1 + STOP_BUFFER_PCT)

                    margin = quote.margin if quote.margin > 0 else price * 10 * 0.1
                    cur_lots = max(1, int(account.balance * POS_RISK_RATIO / margin))

                    vol = cur_lots if pending_signal > 0 else -cur_lots
                    target_pos.set_target_volume(vol)

                    direction = pending_signal
                    entry_price = price
                    entry_name = pending_name
                    hold_bars = 0
                    daily_entry_count += 1
                    init_lots = cur_lots     # 记录首仓(金字塔加仓参考)
                    peak_price = price       # 初始化峰值价格

                    total = entry_trend_score + entry_pullback_score
                    tag = '>> 做多' if direction > 0 else '<< 做空'
                    log(f"  {tag} {cur_lots}手 | "
                        f"总分:{total}(趋势{entry_trend_score}+回踩{entry_pullback_score}) | "
                        f"15min确认 | 日线:{trend_map[trend_dir]} | "
                        f"价格:{price:.1f} | 止损:{stop_price:.1f} | "
                        f"权益:{account.balance:,.0f} | 保证金/手:{margin:,.0f}")
                    emit({
                        'type': 'trade_open', 'dir': direction,
                        'price': round(price, 1), 'signal': entry_name,
                        'trend': trend_map[trend_dir],
                        'lots': cur_lots, 'cur_pos': cur_lots, 'time': bar_time(),
                    })
                    all_trades.append({
                        '时间': bar_time(), '操作': '开仓',
                        '方向': '多' if direction > 0 else '空',
                        '信号': entry_name, '手数': cur_lots,
                        '价格': round(price, 2), '盈亏%': None,
                        '说明': (f"总分:{total} | 日线:{trend_map[trend_dir]} | "
                                 f"止损:{stop_price:.1f}"),
                        '当前持仓': cur_lots,
                        '趋势得分': entry_trend_score,
                        '回踩得分': entry_pullback_score,
                        '总分': total,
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
                                 '价格', '盈亏%', '当前持仓', '说明',
                                 '趋势得分', '回踩得分', '总分'])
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
