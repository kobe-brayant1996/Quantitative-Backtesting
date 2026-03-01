"""
============================================================
  缠论「看大做小 顺势而为」回测策略
============================================================
  理论来源: P020230410490474818370.pdf — 赵丽泉《技术分析与实盘模拟》

  核心思想:
    "小级别服从大级别" —— 看大做小, 顺势而为
    大级别定方向(周线+日线), 小级别找买卖点(1H), 最小级别精确进场(15min)

  缠论算法(严格按PDF实现):
    ① 分型(P7-8):   顶分型/底分型 — 三K线高低点关系
    ② 包含(P9-13):  方向性合并 — 向上取高, 向下取低
    ③ 笔(P14-18):   一顶一底交替, 中间至少一K线
    ④ 中枢(P24-31): 至少三段重叠, ZG/ZD/GG/DD
    ⑤ 走势(P32-36): 盘整=一中枢, 趋势=两中枢+
    ⑥ 背驰(P43-45): MACD面积比较, 力度衰竭
    ⑦ 买卖点(P49-54): 一二三类买卖点, 基于中枢关系

  级别体系:
    周线 → 宏观方向(EMA趋势)
    日线 → 趋势确认(中枢+走势类型+背驰)
    1小时 → 信号层(缠论买卖点识别)
    15分钟 → 操作层(分型确认进场 + 通道跟踪出场)

  平仓机制:
    1. 15分钟通道跟踪(笔端点): 破通道减仓→不破前高再破→全平
    2. 大级别趋势反转强制平仓
    3. 硬止损安全网

  用法:
    控制台: python chan_look_big_trade_small.py
    Web UI: 配合 app.py 使用 (run_backtest 接口)
============================================================
"""

import numpy as np
from datetime import date
from collections import Counter
from tqsdk import TqApi, TqAuth, TqBacktest, TargetPosTask

try:
    from tqsdk.backtest import BacktestFinished
except ImportError:
    BacktestFinished = Exception


# ================================================================
#                         策略配置
# ================================================================
SYMBOL = "DCE.ma2509"

WEEKLY_PERIOD  = 7 * 86400        # 周线
DAILY_PERIOD   = 86400             # 日线
SIGNAL_PERIOD  = 3600              # 1小时(信号)
ENTRY_PERIOD   = 900               # 15分钟(操作)

KLINE_COUNT        = 200
WEEKLY_KLINE_COUNT = 50

# 缠论参数
MIN_BI_BARS    = 5                 # 笔: 顶底之间最少K线数
MIN_BI_BARS_15 = 3                 # 15分钟笔允许更短

# 风控参数
HARD_STOP_PCT  = 5.0               # 硬止损%
MAX_POS        = 2                 # 满仓手数
COOLDOWN_BARS  = 2                 # 平仓后冷却(15min K线数)
SIGNAL_EXPIRE  = 8                 # 1H信号有效期(15min K线数)
MIN_HOLD_BARS  = 2                 # 开仓后最少持有N根15min

START_DATE = date(2025, 3, 1)
END_DATE   = date(2025, 8, 31)


# ================================================================
#                    缠论核心算法 — 严格按PDF实现
# ================================================================

def ema(data, period):
    """指数移动平均"""
    result = np.empty_like(data, dtype=float)
    result[0] = data[0]
    alpha = 2.0 / (period + 1)
    for i in range(1, len(data)):
        result[i] = alpha * data[i] + (1 - alpha) * result[i - 1]
    return result


def process_inclusion(highs, lows):
    """
    K线包含关系处理 (PDF P9-P13)

    规则:
      包含: 一K线高低点全在另一K线范围内
      合并方向: 看第n根与第n-1根的关系
        - 向上(n高 > n-1高): 取max(高), max(低)
        - 向下(n低 < n-1低): 取min(高), min(低)
      顺序: 先合并第1,2根, 结果再与第3根比较, 依次进行
    """
    if len(highs) < 2:
        return highs.copy(), lows.copy()

    # 用列表逐根处理, 模拟PDF描述的顺序合并
    merged_h = [highs[0]]
    merged_l = [lows[0]]

    for i in range(1, len(highs)):
        prev_h = merged_h[-1]
        prev_l = merged_l[-1]
        cur_h = highs[i]
        cur_l = lows[i]

        # 判断包含关系
        is_included = (cur_h <= prev_h and cur_l >= prev_l) or \
                      (cur_h >= prev_h and cur_l <= prev_l)

        if is_included:
            # 确定合并方向: 看前一根相对更前一根的关系
            if len(merged_h) >= 2:
                going_up = merged_h[-1] > merged_h[-2]
            else:
                going_up = cur_h >= prev_h

            if going_up:
                # 向上包含: 取高点最高, 低点最高
                merged_h[-1] = max(prev_h, cur_h)
                merged_l[-1] = max(prev_l, cur_l)
            else:
                # 向下包含: 取高点最低, 低点最低
                merged_h[-1] = min(prev_h, cur_h)
                merged_l[-1] = min(prev_l, cur_l)
        else:
            merged_h.append(cur_h)
            merged_l.append(cur_l)

    return np.array(merged_h), np.array(merged_l)


def find_fractals(highs, lows):
    """
    分型识别 (PDF P7-P8)

    顶分型: 第二K线高点是三K线最高, 低点也是三K线最高
    底分型: 第二K线低点是三K线最低, 高点也是三K线最低

    返回: [(index, 'top'/'bot', price), ...]
    """
    fractals = []
    n = len(highs)
    for i in range(1, n - 1):
        # 顶分型
        if highs[i] > highs[i-1] and highs[i] > highs[i+1] and \
           lows[i] > lows[i-1] and lows[i] > lows[i+1]:
            fractals.append((i, 'top', highs[i]))
        # 底分型
        elif lows[i] < lows[i-1] and lows[i] < lows[i+1] and \
             highs[i] < highs[i-1] and highs[i] < highs[i+1]:
            fractals.append((i, 'bot', lows[i]))
    return fractals


def build_strokes(fractals, min_gap=5):
    """
    笔的划分 (PDF P14-P18)

    规则:
      1. 必须一顶一底交替
      2. 顶和底之间至少有一K线不属于分型 (min_gap控制)
      3. 同类分型保留更极端的: 顶取高, 底取低 (PDF P17 步骤2)
      4. 顶分型最高K线区间需高于底分型最低K线区间 (PDF P16)
    """
    if len(fractals) < 2:
        return fractals

    # 步骤1: 同类分型去重 — 顶取高者, 底取低者
    cleaned = [fractals[0]]
    for fx in fractals[1:]:
        if fx[1] == cleaned[-1][1]:
            # 同类: 顶取更高, 底取更低
            if fx[1] == 'top' and fx[2] > cleaned[-1][2]:
                cleaned[-1] = fx
            elif fx[1] == 'bot' and fx[2] < cleaned[-1][2]:
                cleaned[-1] = fx
        else:
            cleaned.append(fx)

    # 步骤2: 检查间距, 不满足则保留更极端的
    strokes = [cleaned[0]]
    for fx in cleaned[1:]:
        last = strokes[-1]
        if fx[1] == last[1]:
            # 同类(理论上经过步骤1不会出现, 但作为安全检查)
            if fx[1] == 'top' and fx[2] > last[2]:
                strokes[-1] = fx
            elif fx[1] == 'bot' and fx[2] < last[2]:
                strokes[-1] = fx
        else:
            if fx[0] - last[0] >= min_gap:
                strokes.append(fx)
            else:
                # 间距不够: 保留更极端的
                if fx[1] == 'top' and fx[2] > last[2]:
                    strokes[-1] = fx
                elif fx[1] == 'bot' and fx[2] < last[2]:
                    strokes[-1] = fx

    return strokes


def find_centers(strokes):
    """
    中枢识别 (PDF P24-P31)

    定义: 被至少三个连续次级别走势重叠的部分
    实际: 取连续三笔, 计算重叠区间
      ZG = min(三笔中的顶价格) — 中枢上沿
      ZD = max(三笔中的底价格) — 中枢下沿
      GG = max(所有高点)        — 中枢最高
      DD = min(所有低点)        — 中枢最低
      若 ZG > ZD, 则中枢成立

    中枢关系 (PDF P28 中心定理):
      后DD > 前GG → 上涨趋势
      后GG < 前DD → 下跌趋势
      重叠 → 中枢扩展(更大级别)
    """
    if len(strokes) < 4:
        return []

    centers = []
    i = 0
    while i < len(strokes) - 3:
        # 取连续4个端点(3段)
        seg = strokes[i:i+4]
        tops = [s[2] for s in seg if s[1] == 'top']
        bots = [s[2] for s in seg if s[1] == 'bot']

        if len(tops) >= 1 and len(bots) >= 1:
            zg = min(tops)    # 中枢上沿: 顶中最低
            zd = max(bots)    # 中枢下沿: 底中最高
            gg = max(tops)    # 最高
            dd = min(bots)    # 最低

            if zg > zd:
                # 中枢成立, 尝试延伸
                center = {
                    'zg': zg, 'zd': zd, 'gg': gg, 'dd': dd,
                    'zz': (zg + zd) / 2,
                    'start_idx': seg[0][0], 'end_idx': seg[-1][0],
                    'stroke_start': i, 'stroke_end': i + 3,
                }

                # 延伸: 后续笔若仍与[ZD,ZG]重叠, 中枢延续 (PDF P29)
                j = i + 4
                while j < len(strokes):
                    s = strokes[j]
                    if s[1] == 'top' and s[2] >= zd:
                        center['gg'] = max(center['gg'], s[2])
                        center['end_idx'] = s[0]
                        center['stroke_end'] = j
                    elif s[1] == 'bot' and s[2] <= zg:
                        center['dd'] = min(center['dd'], s[2])
                        center['end_idx'] = s[0]
                        center['stroke_end'] = j
                    else:
                        break
                    j += 1

                centers.append(center)
                i = center['stroke_end'] + 1
                continue

        i += 1

    return centers


def classify_trend(centers, current_price):
    """
    走势类型判断 (PDF P32-P36)

    盘整: 只有一个中枢
    上涨趋势: 两个以上中枢, 后中枢DD > 前中枢GG
    下跌趋势: 两个以上中枢, 后中枢GG < 前中枢DD
    中枢扩展: 后中枢与前中枢有重叠 → 更大级别盘整

    返回: 1=上涨趋势, -1=下跌趋势, 0=盘整/无法判断
    """
    if len(centers) < 1:
        return 0, "无中枢"

    if len(centers) == 1:
        c = centers[0]
        if current_price > c['zg']:
            return 1, "盘整偏多"
        elif current_price < c['zd']:
            return -1, "盘整偏空"
        return 0, "盘整震荡"

    # 两个以上中枢: 比较相邻中枢关系
    last = centers[-1]
    prev = centers[-2]

    if last['dd'] > prev['gg']:
        # 后中枢最低 > 前中枢最高 → 上涨趋势
        return 1, "上涨趋势"
    elif last['gg'] < prev['dd']:
        # 后中枢最高 < 前中枢最低 → 下跌趋势
        return -1, "下跌趋势"
    else:
        # 中枢重叠 → 更大级别盘整
        if current_price > last['zg']:
            return 1, "扩展偏多"
        elif current_price < last['zd']:
            return -1, "扩展偏空"
        return 0, "中枢扩展"


def calc_macd(closes):
    """MACD计算 (PDF P39: DIF=EMA12-EMA26, DEA=EMA(DIF,9), MACD柱=(DIF-DEA)*2)"""
    diff = ema(closes, 12) - ema(closes, 26)
    dea = ema(diff, 9)
    macd = (diff - dea) * 2
    return diff, dea, macd


def check_divergence(closes, macd, strokes, direction, lookback=30):
    """
    背驰判断 (PDF P43-P45)

    趋势背驰: 围绕中枢, C段MACD面积 < A段MACD面积
              "价格新高(低), MACD面积缩小 → 力度衰竭"
    盘整背驰: 类似方法, 在盘整中应用

    direction: 'top'=判断顶背驰, 'bot'=判断底背驰
    """
    n = len(closes)
    if n < lookback * 2:
        return False

    cur = slice(-lookback, None)
    pre = slice(-lookback * 2, -lookback)

    if direction == 'top':
        # 顶背驰: 价格创新高但MACD红柱面积缩小
        cur_area = float(np.sum(np.maximum(macd[cur], 0)))
        pre_area = float(np.sum(np.maximum(macd[pre], 0)))
        price_new_high = float(np.max(closes[cur])) >= float(np.max(closes[pre])) * 0.995
        return price_new_high and pre_area > 0 and cur_area < pre_area * 0.8
    else:
        # 底背驰: 价格创新低但MACD绿柱面积缩小
        cur_area = float(np.sum(np.abs(np.minimum(macd[cur], 0))))
        pre_area = float(np.sum(np.abs(np.minimum(macd[pre], 0))))
        price_new_low = float(np.min(closes[cur])) <= float(np.min(closes[pre])) * 1.005
        return price_new_low and pre_area > 0 and cur_area < pre_area * 0.8


def analyze(klines, min_bi=5, div_period=30):
    """
    综合缠论分析 — 完成从K线到买卖点的全流程

    返回:
      trend: 趋势方向 (1/-1/0)
      trend_name: 趋势描述
      strokes: 笔端点列表
      centers: 中枢列表
      top_div/bot_div: 顶底背驰
      macd_last: 最新MACD值
      ema_trend: EMA趋势方向
      buy_points/sell_points: 买卖点信号
    """
    h = np.array(klines['high'], dtype=float)
    l = np.array(klines['low'], dtype=float)
    c = np.array(klines['close'], dtype=float)

    valid = ~(np.isnan(h) | np.isnan(l) | np.isnan(c))
    h, l, c = h[valid], l[valid], c[valid]

    empty = {
        'trend': 0, 'trend_name': '数据不足',
        'strokes': [], 'centers': [],
        'top_div': False, 'bot_div': False,
        'macd_last': 0, 'ema_trend': 0,
        'buy_points': [], 'sell_points': [],
        'last_price': 0,
    }
    if len(c) < 30:
        return empty

    # 1. K线包含处理 (PDF P9-P13)
    ph, pl = process_inclusion(h, l)

    # 2. 分型识别 (PDF P7-P8)
    fractals = find_fractals(ph, pl)

    # 3. 笔的划分 (PDF P14-P18)
    strokes = build_strokes(fractals, min_bi)

    # 4. 中枢识别 (PDF P24-P31)
    centers = find_centers(strokes)

    # 5. 走势类型判断 (PDF P32-P36)
    trend, trend_name = classify_trend(centers, c[-1])

    # 6. MACD与背驰 (PDF P37-P45)
    diff, dea, macd = calc_macd(c)
    top_div = check_divergence(c, macd, strokes, 'top', div_period)
    bot_div = check_divergence(c, macd, strokes, 'bot', div_period)

    # 7. EMA趋势辅助
    ema20 = ema(c, 20)
    ema_trend = 1 if c[-1] > ema20[-1] else (-1 if c[-1] < ema20[-1] else 0)

    # 8. 买卖点识别 (PDF P49-P54)
    buy_points, sell_points = find_buy_sell_points(strokes, centers, c, macd)

    return {
        'trend': trend, 'trend_name': trend_name,
        'strokes': strokes, 'centers': centers,
        'top_div': top_div, 'bot_div': bot_div,
        'macd_last': float(macd[-1]) if len(macd) > 0 else 0,
        'ema_trend': ema_trend,
        'buy_points': buy_points, 'sell_points': sell_points,
        'last_price': float(c[-1]),
    }


def find_buy_sell_points(strokes, centers, closes, macd):
    """
    买卖点识别 (PDF P49-P54)

    一买: 下跌趋势末端, 最后一段下跌背驰 → 转折买点
          "趋势中, 离开最后中枢的走势段背驰 → 一类买点"
    二买: 一买后上涨, 回踩不破一买低点 → 二类买点
          "第一次回踩, 不创新低"
    三买: 离开中枢上沿(ZG)后, 回踩不跌回中枢 → 三类买点
          "离开中枢后回抽不重新回到中枢内" (PDF P26 定理三)

    卖点镜像对称
    """
    buy_points = []
    sell_points = []

    if len(strokes) < 4 or len(centers) < 1:
        return buy_points, sell_points

    last_center = centers[-1]
    zg, zd = last_center['zg'], last_center['zd']

    # --- 三类买卖点 (最常见, 优先检测) ---
    # 三买: 最后一个底在中枢上沿(ZG)之上 → 回踩不入中枢
    # 三卖: 最后一个顶在中枢下沿(ZD)之下 → 反弹不入中枢
    for s in reversed(strokes[-6:]):
        if s[1] == 'bot' and s[2] > zg:
            buy_points.append(('三买', s, '回踩不入中枢'))
            break
        elif s[1] == 'bot' and s[2] > zd and s[2] <= zg:
            # 回踩进入中枢但未破下沿, 可能的二买
            break

    for s in reversed(strokes[-6:]):
        if s[1] == 'top' and s[2] < zd:
            sell_points.append(('三卖', s, '反弹不入中枢'))
            break
        elif s[1] == 'top' and s[2] < zg and s[2] >= zd:
            break

    # --- 一类买卖点(背驰) ---
    # 一买: 最近底分型处, 存在底背驰
    n = len(closes)
    if n > 60:
        last_bot = None
        last_top = None
        for s in reversed(strokes):
            if s[1] == 'bot' and last_bot is None:
                last_bot = s
            elif s[1] == 'top' and last_top is None:
                last_top = s
            if last_bot and last_top:
                break

        if last_bot and last_bot[2] < zd:
            # 底在中枢下方, 检查背驰
            lookback = min(30, n // 3)
            cur_slice = slice(-lookback, None)
            pre_slice = slice(-lookback * 2, -lookback)
            if n >= lookback * 2:
                cur_area = float(np.sum(np.abs(np.minimum(macd[cur_slice], 0))))
                pre_area = float(np.sum(np.abs(np.minimum(macd[pre_slice], 0))))
                price_lower = float(np.min(closes[cur_slice])) <= float(np.min(closes[pre_slice])) * 1.005
                if price_lower and pre_area > 0 and cur_area < pre_area * 0.8:
                    buy_points.append(('一买', last_bot, '趋势背驰'))

        if last_top and last_top[2] > zg:
            lookback = min(30, n // 3)
            cur_slice = slice(-lookback, None)
            pre_slice = slice(-lookback * 2, -lookback)
            if n >= lookback * 2:
                cur_area = float(np.sum(np.maximum(macd[cur_slice], 0)))
                pre_area = float(np.sum(np.maximum(macd[pre_slice], 0)))
                price_higher = float(np.max(closes[cur_slice])) >= float(np.max(closes[pre_slice])) * 0.995
                if price_higher and pre_area > 0 and cur_area < pre_area * 0.8:
                    sell_points.append(('一卖', last_top, '趋势背驰'))

    # --- 二类买卖点 ---
    # 二买: 最后两个底中, 后底高于前底, 且后底在中枢附近
    bots = [s for s in strokes if s[1] == 'bot']
    tops = [s for s in strokes if s[1] == 'top']

    if len(bots) >= 2:
        if bots[-1][2] > bots[-2][2] and bots[-1][2] <= zg * 1.01:
            buy_points.append(('二买', bots[-1], '不创新低'))

    if len(tops) >= 2:
        if tops[-1][2] < tops[-2][2] and tops[-1][2] >= zd * 0.99:
            sell_points.append(('二卖', tops[-1], '不创新高'))

    return buy_points, sell_points


# ================================================================
#          多级别信号系统 — "看大做小, 顺势而为"
# ================================================================

def get_weekly_trend(kl_weekly):
    """
    周线宏观方向判断
    用EMA10判断大趋势方向, 加适当容忍度避免频繁翻转
    """
    c = np.array(kl_weekly['close'], dtype=float)
    c = c[~np.isnan(c)]
    if len(c) < 10:
        return 0
    ema10 = ema(c, 10)
    if c[-1] > ema10[-1] * 1.002:
        return 1
    elif c[-1] < ema10[-1] * 0.998:
        return -1
    return 0


def get_big_trend(weekly_trend, daily_result):
    """
    大级别共振判断 (PDF P52: "小级别服从大级别")

    周线定方向 + 日线确认:
    - 日线趋势+EMA同向 → 日线确认
    - 日线确认与周线同向 → 大级别共振(最强信号)
    - 周线中性时, 只看日线
    """
    dt = daily_result['trend']
    de = daily_result['ema_trend']

    # 日线双确认: 趋势方向+EMA方向一致
    daily_confirmed = 0
    if dt > 0 and de > 0:
        daily_confirmed = 1
    elif dt < 0 and de < 0:
        daily_confirmed = -1

    # 周线+日线共振
    if weekly_trend > 0 and daily_confirmed > 0:
        return 1    # 强多
    if weekly_trend < 0 and daily_confirmed < 0:
        return -1   # 强空

    # 周线中性时参考日线
    if weekly_trend == 0 and daily_confirmed != 0:
        return daily_confirmed

    # 周线有方向但日线不确认, 降级使用周线
    if weekly_trend != 0 and daily_confirmed == 0:
        if dt == weekly_trend or de == weekly_trend:
            return weekly_trend

    return 0


def get_signal_1h(result_1h, big_trend):
    """
    1小时级别信号 — 缠论买卖点识别 (PDF P49-P54)

    在大级别方向指引下, 寻找同向的缠论买卖点:
    - 大趋势向上 → 只找买点(一买/二买/三买)
    - 大趋势向下 → 只找卖点(一卖/二卖/三卖)

    额外过滤:
    - EMA方向不得与大趋势矛盾
    - 必须有中枢存在(PDF P50: "买卖点都必然对应着一个中枢")
    - 至少4个分型端点
    """
    strokes = result_1h['strokes']
    centers = result_1h['centers']
    buy_points = result_1h['buy_points']
    sell_points = result_1h['sell_points']

    if len(strokes) < 4:
        return 0, ""

    # EMA方向过滤: 不与大趋势矛盾
    if big_trend > 0 and result_1h['ema_trend'] < 0:
        return 0, ""
    if big_trend < 0 and result_1h['ema_trend'] > 0:
        return 0, ""

    # 必须有中枢 (PDF P50)
    if len(centers) < 1:
        return 0, ""

    last = strokes[-1]

    # 大趋势向上 → 寻找买点
    if big_trend > 0 and last[1] == 'bot':
        # 优先级: 三买 > 一买 > 二买
        for btype, bp, reason in buy_points:
            if btype == '三买':
                return 1, f"三买({reason})"
        for btype, bp, reason in buy_points:
            if btype == '一买':
                return 1, f"一买({reason})"
        for btype, bp, reason in buy_points:
            if btype == '二买':
                return 1, f"二买({reason})"

        # 如果没有明确买点, 但底背驰+MACD金叉迹象
        if result_1h['bot_div'] and result_1h['macd_last'] > 0:
            return 1, "底背驰+MACD转多"

    # 大趋势向下 → 寻找卖点
    if big_trend < 0 and last[1] == 'top':
        for stype, sp, reason in sell_points:
            if stype == '三卖':
                return -1, f"三卖({reason})"
        for stype, sp, reason in sell_points:
            if stype == '一卖':
                return -1, f"一卖({reason})"
        for stype, sp, reason in sell_points:
            if stype == '二卖':
                return -1, f"二卖({reason})"

        if result_1h['top_div'] and result_1h['macd_last'] < 0:
            return -1, "顶背驰+MACD转空"

    return 0, ""


def confirm_entry_15m(result_15m, signal_dir):
    """
    15分钟进场确认 — 区间套精确入场 (PDF P55-P57)

    "先找到大一点级别的背驰段, 然后用小级别的背驰来找精确买点"
    (PDF P65 操作策略)

    确认条件:
    - 做多: 15min出现底分型(局部低点确认)
    - 做空: 15min出现顶分型(局部高点确认)
    """
    strokes = result_15m['strokes']
    if len(strokes) < 2:
        return False

    last = strokes[-1]
    if signal_dir > 0 and last[1] == 'bot':
        return True
    if signal_dir < 0 and last[1] == 'top':
        return True
    return False


def get_15m_channel(result):
    """
    15分钟通道 — 用笔端点作为通道边界

    下轨: 最近的底分型价格
    上轨: 最近的顶分型价格
    """
    strokes = result['strokes']
    ch_low, ch_high = None, None
    for s in reversed(strokes):
        if s[1] == 'bot' and ch_low is None:
            ch_low = s[2]
        elif s[1] == 'top' and ch_high is None:
            ch_high = s[2]
        if ch_low is not None and ch_high is not None:
            break
    return ch_low, ch_high


# ================================================================
#                    回测引擎 (供 app.py 和 main 共用)
# ================================================================

def run_backtest(on_event=None, stop_flag=None):
    """
    运行回测。

    参数:
        on_event: 回调函数, 用于推送事件到Web UI
        stop_flag: callable, 返回True时停止
    返回:
        (stats, trade_log)
    """
    def emit(evt):
        if on_event:
            on_event(evt)

    def log(msg):
        print(msg)
        emit({'type': 'log', 'msg': msg})

    log("=" * 60)
    log("  缠论「看大做小 顺势而为」回测策略")
    log("=" * 60)
    log(f"  品种:       {SYMBOL}")
    log(f"  大级别:     周线EMA方向 + 日线缠论(中枢/走势/背驰)")
    log(f"  信号级别:   1小时缠论买卖点(一二三类)")
    log(f"  操作级别:   15分钟分型确认 + 通道跟踪出场")
    log(f"  安全网:     {HARD_STOP_PCT}%硬止损 | 大级别趋势反转平仓")
    log(f"  回测区间:   {START_DATE} ~ {END_DATE}")
    log("=" * 60)

    api = TqApi(
        backtest=TqBacktest(start_dt=START_DATE, end_dt=END_DATE),
        auth=TqAuth("charon123456", "cHARON123456")
    )

    # 订阅K线
    try:
        kl_weekly = api.get_kline_serial(SYMBOL, WEEKLY_PERIOD, WEEKLY_KLINE_COUNT)
        has_weekly = True
    except Exception:
        kl_weekly = None
        has_weekly = False
        log("  [周线订阅失败, 仅用日线判断趋势]")

    kl_daily = api.get_kline_serial(SYMBOL, DAILY_PERIOD, KLINE_COUNT)
    kl_1h    = api.get_kline_serial(SYMBOL, SIGNAL_PERIOD, KLINE_COUNT)
    kl_15m   = api.get_kline_serial(SYMBOL, ENTRY_PERIOD, KLINE_COUNT)

    account    = api.get_account()
    target_pos = TargetPosTask(api, SYMBOL)

    # ---- 策略状态 ----
    direction    = 0
    entry_price  = 0.0
    entry_name   = ""
    cooldown     = 0
    hold_bars    = 0

    # 通道跟踪状态
    channel_stage    = 0      # 0=满仓跟踪, 1=减仓观察
    hold_peak        = 0.0
    hold_valley      = 0.0
    high_after_break = 0.0
    low_after_break  = 0.0
    first_break_ch   = 0.0
    first_exit_pnl   = 0.0

    # 1H信号状态
    pending_signal         = 0
    pending_name           = ""
    pending_expire         = 0
    last_signal_stroke_idx = -1

    trade_log = []

    def close_position(exit_type, cur_price):
        nonlocal direction, entry_price, entry_name, cooldown, hold_bars
        nonlocal channel_stage, hold_peak, hold_valley
        nonlocal high_after_break, low_after_break, first_break_ch, first_exit_pnl
        nonlocal pending_signal

        pnl = (cur_price - entry_price) / entry_price * 100 * direction
        if channel_stage == 1:
            avg_pnl = (first_exit_pnl + pnl) / 2
        else:
            avg_pnl = pnl

        target_pos.set_target_volume(0)
        tag = '多' if direction > 0 else '空'
        stage_str = f" (含减仓{first_exit_pnl:+.2f}%)" if channel_stage == 1 else ""
        msg = (f"  [平{tag}] {exit_type} | {entry_price:.1f}->{cur_price:.1f} | "
               f"盈亏:{avg_pnl:+.2f}%{stage_str} | [{entry_name}]")
        log(msg)

        trade_log.append((exit_type, direction, entry_price, cur_price, avg_pnl, entry_name))
        emit({
            'type': 'trade_close', 'exit_type': exit_type,
            'dir': direction, 'entry': round(entry_price, 1),
            'exit': round(cur_price, 1), 'pnl': round(avg_pnl, 2),
            'signal': entry_name,
        })

        direction = 0; entry_price = 0; entry_name = ""
        cooldown = COOLDOWN_BARS; hold_bars = 0
        channel_stage = 0; hold_peak = 0; hold_valley = 0
        high_after_break = 0; low_after_break = 0
        first_break_ch = 0; first_exit_pnl = 0; pending_signal = 0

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

            # ======== 第1步: 大级别趋势判断 (看大) ========
            wt = get_weekly_trend(kl_weekly) if has_weekly else 0
            daily_result = analyze(kl_daily, MIN_BI_BARS, 30)
            big_trend = get_big_trend(wt, daily_result)

            # ======== 第2步: 持仓管理 (跟踪出场) ========
            if direction != 0:
                hold_bars += 1
                pnl_pct = (price - entry_price) / entry_price * 100 * direction

                # 硬止损
                if pnl_pct <= -HARD_STOP_PCT:
                    close_position('硬止损', price)
                    continue

                # 大级别趋势反转平仓 (PDF P69: "先判断好大级别的走势")
                if (direction == 1 and big_trend == -1) or \
                   (direction == -1 and big_trend == 1):
                    close_position('趋势反转', price)
                    continue

                # 15分钟通道跟踪
                if hold_bars >= MIN_HOLD_BARS:
                    r15 = analyze(kl_15m, MIN_BI_BARS_15, 15)
                    ch_low, ch_high = get_15m_channel(r15)

                    if direction > 0:
                        # === 多头通道跟踪 ===
                        if channel_stage == 0:
                            if price > hold_peak:
                                hold_peak = price
                            if ch_low is not None and price < ch_low:
                                first_exit_pnl = pnl_pct
                                first_break_ch = ch_low
                                high_after_break = price
                                channel_stage = 1
                                target_pos.set_target_volume(1)
                                log(f"  [减仓] 破15min下轨{ch_low:.1f} | "
                                    f"前高{hold_peak:.1f} | 剩1手 | 盈亏:{pnl_pct:+.2f}%")
                                emit({'type': 'trade_reduce', 'price': round(price, 1),
                                      'pnl': round(pnl_pct, 2), 'channel': round(ch_low, 1)})
                        elif channel_stage == 1:
                            if price > high_after_break:
                                high_after_break = price
                            if high_after_break > hold_peak:
                                # 创新高 → 恢复满仓
                                channel_stage = 0
                                hold_peak = high_after_break
                                first_exit_pnl = 0
                                target_pos.set_target_volume(MAX_POS)
                                log(f"  [恢复满仓] 创新高{high_after_break:.1f}")
                            else:
                                has_recovered = high_after_break > first_break_ch
                                if has_recovered and ch_low is not None and price < ch_low:
                                    close_position('二破通道', price)
                                    continue

                    elif direction < 0:
                        # === 空头通道跟踪 ===
                        if channel_stage == 0:
                            if hold_valley == 0 or price < hold_valley:
                                hold_valley = price
                            if ch_high is not None and price > ch_high:
                                first_exit_pnl = pnl_pct
                                first_break_ch = ch_high
                                low_after_break = price
                                channel_stage = 1
                                target_pos.set_target_volume(-1)
                                log(f"  [减仓] 破15min上轨{ch_high:.1f} | "
                                    f"前低{hold_valley:.1f} | 剩1手 | 盈亏:{pnl_pct:+.2f}%")
                                emit({'type': 'trade_reduce', 'price': round(price, 1),
                                      'pnl': round(pnl_pct, 2), 'channel': round(ch_high, 1)})
                        elif channel_stage == 1:
                            if price < low_after_break:
                                low_after_break = price
                            if low_after_break < hold_valley:
                                channel_stage = 0
                                hold_valley = low_after_break
                                first_exit_pnl = 0
                                target_pos.set_target_volume(-MAX_POS)
                                log(f"  [恢复满仓] 创新低{low_after_break:.1f}")
                            else:
                                has_recovered = low_after_break < first_break_ch
                                if has_recovered and ch_high is not None and price > ch_high:
                                    close_position('二破通道', price)
                                    continue

            # ======== 第3步: 1H信号检测 (做小) ========
            if direction == 0 and pending_signal == 0:
                r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                signal, name = get_signal_1h(r1h, big_trend)
                if signal != 0:
                    cur_idx = r1h['strokes'][-1][0] if r1h['strokes'] else -1
                    if cur_idx != last_signal_stroke_idx:
                        pending_signal = signal
                        pending_name = name
                        pending_expire = SIGNAL_EXPIRE
                        last_signal_stroke_idx = cur_idx
                        log(f"  ... 1H信号: [{name}] | 大级别:{trend_map[big_trend]}"
                            f" (周{trend_map[wt]} 日{daily_result['trend_name']})"
                            f" | 等待15min确认...")

            # ======== 第4步: 15分钟精确进场 (区间套) ========
            if direction == 0 and pending_signal != 0:
                r15 = analyze(kl_15m, MIN_BI_BARS_15, 15)
                if confirm_entry_15m(r15, pending_signal):
                    vol = MAX_POS if pending_signal > 0 else -MAX_POS
                    target_pos.set_target_volume(vol)
                    direction = pending_signal
                    entry_price = price
                    entry_name = pending_name
                    hold_bars = 0
                    channel_stage = 0
                    hold_peak = price
                    hold_valley = price
                    high_after_break = 0; low_after_break = 0
                    first_break_ch = 0; first_exit_pnl = 0

                    tag = '>> 做多' if direction > 0 else '<< 做空'
                    log(f"  {tag} {MAX_POS}手 [{pending_name}] | "
                        f"15min分型确认 | 大级别:{trend_map[big_trend]} | "
                        f"价格:{price:.1f}")
                    emit({
                        'type': 'trade_open', 'dir': direction,
                        'price': round(price, 1), 'signal': pending_name,
                        'trend': trend_map[big_trend],
                    })
                    pending_signal = 0
                else:
                    pending_expire -= 1
                    if pending_expire <= 0:
                        log(f"  ... 信号过期: [{pending_name}]")
                        pending_signal = 0

    except BacktestFinished:
        log("\n  回测完成!")
    except KeyboardInterrupt:
        log("\n  用户中断")
    finally:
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

            total_pnl    = sum(t[4] for t in trade_log)
            avg_win      = np.mean([t[4] for t in wins]) if wins else 0
            avg_loss     = np.mean([t[4] for t in losses]) if losses else 0
            profit_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0

            max_dd = 0; cum = 0; peak_equity = 0
            equity_curve = [0]
            for t in trade_log:
                cum += t[4]
                equity_curve.append(round(cum, 2))
                if cum > peak_equity:
                    peak_equity = cum
                dd = peak_equity - cum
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
                'equity_curve': [0],
            }

        log(f"\n  账户权益: {account.balance:.2f}")
        log("=" * 60)

        emit({'type': 'stats', 'data': stats})
        emit({'type': 'complete'})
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
