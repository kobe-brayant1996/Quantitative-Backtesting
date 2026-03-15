"""
============================================================
  缠论「箱体/通道突破反靠」回测策略
============================================================

一、策略原理
──────────
  来源: 赵丽泉《技术分析与实盘模拟》(缠论实战PDF)

  核心思想 —— "小级别服从大级别":
    市场由不同级别的走势嵌套而成。大级别决定主方向,
    小级别提供精确的进出场时机。交易者应先确定大级别
    方向, 再在小级别中寻找同向的突破反靠入场, 即:
      看大 → 定方向(周线+日线判断趋势)
      做小 → 找时机(1小时突破检测, 15分钟反靠确认入场)

  操作手法:
    - 入场(红色箭头): 突破横盘箱体后反靠一下, 或顺大周期趋势
      小周期突破通道反靠
    - 出场(绿色箭头): 反方向破通道 → 平仓

  与传统技术分析的区别:
    - 不依赖单一指标, 而是用分型→笔→中枢→走势→背驰
      这套递归结构, 从几何上分解价格运动
    - 买卖点有严格的数学定义(基于中枢位置关系),
      不是主观画线
    - 多级别联立过滤, 大幅减少噪音信号

二、缠论核心算法 (严格按PDF实现)
──────────────────────────────
  ① 分型(P7-8):
     三根K线的高低点关系构成顶分型(中间最高)或底分型(中间最低)
     分型是所有结构分析的起点

  ② 包含处理(P9-13):
     当两根K线存在包含关系时, 按方向合并:
     向上取高点中的高、低点中的高; 向下取反
     目的: 消除K线噪音, 让分型识别更纯净

  ③ 笔(P14-18):
     一顶一底交替连线, 中间至少隔一根K线
     笔是缠论最小的结构单元, 类似于波浪理论的"波段"

  ④ 中枢(P24-31):
     至少三段(笔)重叠的价格区间, 核心参数:
       ZG = min(各段顶) — 中枢上沿
       ZD = max(各段底) — 中枢下沿
       GG = max(所有高) — 中枢最高
       DD = min(所有低) — 中枢最低
     中枢是多空力量的均衡区, 价格围绕中枢波动

  ⑤ 走势类型(P32-36):
     盘整 = 只有一个中枢(区间震荡)
     趋势 = 两个以上中枢, 且后中枢不与前中枢重叠
       上涨趋势: 后中枢DD > 前中枢GG(中枢逐级上移)
       下跌趋势: 后中枢GG < 前中枢DD(中枢逐级下移)

  ⑥ 背驰(P43-45):
     价格创新高(低)但MACD面积缩小 → 推动力度衰竭
     趋势背驰 = 趋势即将反转的核心信号

  ⑦ 三类买卖点(P49-54):
     一买(一卖): 下跌(上涨)趋势末端背驰 → 转折点
     二买(二卖): 一买(一卖)后第一次回踩(反弹)不破前低(高)
     三买(三卖): 离开中枢后回踩(反弹)不重新进入中枢
     优先级: 三买/卖(最安全) > 一买/卖(最有爆发力) > 二买/卖

三、四级别联立交易系统
──────────────────────
  本策略同时监控四个时间级别, 各司其职:

  ┌─────────┬──────────────────────────────────────────────┐
  │  周线    │ 宏观方向: EMA10判断大趋势, 提供长期参考       │
  │ (7天)   │ 价格 > EMA×1.002 → 多; < EMA×0.998 → 空     │
  ├─────────┼──────────────────────────────────────────────┤
  │  日线    │ 趋势确认: 缠论全套分析(中枢/走势/背驰/EMA)   │
  │ (1天)   │ 趋势+EMA双确认 → 方向明确                    │
  │         │ 笔结构反靠不破前低/高 → 趋势反转信号          │
  ├─────────┼──────────────────────────────────────────────┤
  │  1小时   │ 突破检测: 在大级别方向指引下检测箱体/通道突破   │
  │         │ 大趋势向上 → 检测向上突破; 向下 → 检测向下突破 │
  │         │ 附加过滤: EMA方向不矛盾 + 必须有中枢          │
  ├─────────┼──────────────────────────────────────────────┤
  │  15分钟  │ 反靠确认: 价格回到突破位附近 + 分型止跌/止涨   │
  │         │ 做多等底分型, 做空等顶分型 → 反靠精确入场      │
  │         │ 笔结构: 做多不破前低, 做空不破前高             │
  └─────────┴──────────────────────────────────────────────┘

四、大级别趋势判断逻辑 (get_big_trend)
──────────────────────────────────────
  采用五级优先级, 兼顾稳健性与灵活性:

  优先级①: 周线+日线共振 → 最强信号
    周线和日线同时确认同一方向, 确定性最高

  优先级②: 日线双确认(趋势+EMA同向) → 日线自身足以定方向
    即使周线方向不同或中性, 日线明确即可交易
    适用场景: 品种处于日线级别独立趋势(如碳酸锂2025上半年)

  优先级③: 日线笔结构 — 反靠不破前低/前高
    价格离开中枢(出通道) → 回踩/回抽(反靠) → 不创新低/高
    形成更高的底(多头)或更低的顶(空头) → 趋势反转确认
    配合日线趋势或EMA至少一个维度同向, 避免误判

  优先级④: 周线有方向 + 日线至少一个维度同向 → 降级兜底

  优先级⑤: 日线EMA有方向 + 周线不反向 → 弱方向信号
    场景: 周线中性(价格接近EMA10), 但日线EMA已明确偏空/偏多
    适用: 早期趋势中, 周线还未确认, 但日线EMA已先行表态

五、仓位与风控体系 — 分阶段建仓 + 结构破坏出场(先减后平)
──────────────────────────────────────────────────────────
  建仓: 1H通道突破(优先) → 15min反靠确认 → 首次建仓
  加仓: 持仓中1H更深突破(箱体) → 15min分型确认 → 加仓一次
  开仓手数: 权益 × 20% / 每手保证金 = 动态手数

  出场条件 (先减后平):
    15min结构破坏: 做空时后顶>前顶 / 做多时后底<前底 → 减仓(平一半)
    1H结构破坏:   做空时后顶>前顶 / 做多时后底<前底 → 全平剩余
    结构止损:     突破位反向1.5% → 全平

  安全网 (始终生效):
    趋势反转: 大级别方向翻转 → 无条件全平
    硬止损: 亏损达5% → 强制平仓

六、适用场景与局限
──────────────────
  适用:
    - 有明确趋势的品种和时段(单边上涨/下跌)
    - 波动率适中的期货品种
    - 中长线持仓(持仓周期通常数天到数周)

  局限:
    - 震荡市表现较差(大级别无方向 → 不开仓, 或频繁止损)
    - 对K线数据质量敏感(缠论结构依赖精确的高低点)
    - 信号相对保守(四级过滤导致入场机会较少)

七、用法
────────
  控制台: python chan_look_big_trade_small.py
  Web UI: 配合 app.py 使用 (run_backtest 接口)
  新增策略: 声明 STRATEGY_NAME, 实现 run_backtest() 即可
============================================================
"""

import os
import re
import numpy as np
import pandas as pd
from datetime import date, datetime as dt_cls
from collections import Counter
from tqsdk import TqApi, TqAuth, TqBacktest, TargetPosTask

try:
    from tqsdk.backtest import BacktestFinished
except ImportError:
    BacktestFinished = Exception


# ================================================================
#                         策略配置
# ================================================================
# STRATEGY_NAME: 策略注册名, 用于Web UI下拉框显示和Excel结果归类
STRATEGY_NAME = "缠论突破反靠"

# 默认回测品种 (命令行直接运行时使用, Web UI会传入用户选择的品种)
SYMBOL = "DCE.ma2509"

# 四级别K线周期 — 构成"看大做小"的完整级别体系
WEEKLY_PERIOD  = 7 * 86400        # 周线 — 宏观方向
DAILY_PERIOD   = 86400             # 日线 — 趋势确认
SIGNAL_PERIOD  = 3600              # 1小时 — 信号层(缠论买卖点)
ENTRY_PERIOD   = 900               # 15分钟 — 操作层(分型入场+通道出场)

KLINE_COUNT        = 200           # 日线/1H/15min K线数量
WEEKLY_KLINE_COUNT = 50            # 周线K线数量(周线数据较少)

# 缠论参数
MIN_BI_BARS    = 5                 # 笔: 顶底之间最少K线数(越大越过滤噪音)
MIN_BI_BARS_15 = 3                 # 15分钟笔允许更短(操作级别需要灵敏)

# 风控参数
HARD_STOP_PCT  = 5.0               # 硬止损% — 绝对安全网, 防止极端行情
POS_RISK_RATIO = 0.2               # 每次开仓使用权益的20% — 控制单笔风险
COOLDOWN_BARS  = 2                 # 平仓后冷却2根15min — 避免情绪化连续交易
SIGNAL_EXPIRE  = 16                # 1H信号有效期16根15min(=4小时) — 给反靠更多时间
MIN_HOLD_BARS  = 2                 # 开仓后最少持有2根15min — 给趋势发展空间

# 突破反靠参数
BREAKOUT_CONFIRM_BARS = 2          # 突破后至少维持2根K线确认
PULLBACK_NEAR_PCT = 0.03           # 反靠到突破位附近的容差(3%) — 分型价格检查
STRUCTURE_STOP_PCT = 0.025         # 结构止损(2.5%) — 突破位反向2.5%平仓
REDUCE_MIN_PCT = 0.003             # 15min减仓最小显著性(0.3%) — 后顶/后底至少差0.3%才触发

START_DATE = date(2025, 3, 1)
END_DATE   = date(2025, 8, 31)

# 交易所品种映射 (简写 → 交易所前缀)
EXCHANGE_MAP = {
    # SHFE 上期所
    'rb': 'SHFE', 'hc': 'SHFE', 'ss': 'SHFE', 'wr': 'SHFE',
    'cu': 'SHFE', 'al': 'SHFE', 'zn': 'SHFE', 'pb': 'SHFE',
    'ni': 'SHFE', 'sn': 'SHFE', 'au': 'SHFE', 'ag': 'SHFE',
    'ru': 'SHFE', 'fu': 'SHFE', 'bu': 'SHFE', 'sp': 'SHFE',
    'ao': 'SHFE', 'br': 'SHFE',
    # DCE 大商所
    'i': 'DCE', 'j': 'DCE', 'jm': 'DCE', 'jd': 'DCE',
    'm': 'DCE', 'y': 'DCE', 'p': 'DCE', 'a': 'DCE', 'b': 'DCE',
    'c': 'DCE', 'cs': 'DCE', 'lh': 'DCE',
    'l': 'DCE', 'pp': 'DCE', 'v': 'DCE', 'eb': 'DCE',
    'eg': 'DCE', 'pg': 'DCE', 'rr': 'DCE', 'fb': 'DCE', 'bb': 'DCE',
    # CZCE 郑商所 (品种代码大写)
    'TA': 'CZCE', 'MA': 'CZCE', 'SA': 'CZCE', 'FG': 'CZCE',
    'CF': 'CZCE', 'CY': 'CZCE', 'SR': 'CZCE',
    'OI': 'CZCE', 'RM': 'CZCE', 'PK': 'CZCE',
    'AP': 'CZCE', 'CJ': 'CZCE', 'PF': 'CZCE',
    'UR': 'CZCE', 'SF': 'CZCE', 'SM': 'CZCE',
    'ZC': 'CZCE', 'SH': 'CZCE',
    # INE 能源中心
    'sc': 'INE', 'nr': 'INE', 'lu': 'INE', 'bc': 'INE',
    # CFFEX 中金所
    'IF': 'CFFEX', 'IH': 'CFFEX', 'IC': 'CFFEX', 'IM': 'CFFEX',
    'T': 'CFFEX', 'TF': 'CFFEX', 'TS': 'CFFEX', 'TL': 'CFFEX',
    # GFEX 广期所
    'si': 'GFEX', 'lc': 'GFEX',
}


def _contract_suffix(end_date, exchange):
    """根据回测结束日期计算合约后缀: 取结束月份的下一个月"""
    year = end_date.year
    month = end_date.month + 1
    if month > 12:
        month = 1
        year += 1
    if exchange == 'CZCE':
        return f"{year % 10}{month:02d}"           # CZCE 3位: 509
    return f"{year % 100:02d}{month:02d}"          # 其他 4位: 2509


def resolve_symbol(symbol, end_date=None):
    """
    解析合约代码:
      rb        + end_date → SHFE.rb2509   (品种简写 → 按结束日期定合约)
      rb2501               → SHFE.rb2501   (合约简写 → 指定合约)
      SHFE.rb   + end_date → SHFE.rb2509   (品种全称 → 按结束日期定合约)
      SHFE.rb2501          → SHFE.rb2501   (合约全称 → 直接返回)
      KQ.m@SHFE.rb         → KQ.m@SHFE.rb (已是主力连续 → 直接返回)
    如果没有 end_date, 则退回 KQ.m@ 主力连续。
    """
    if symbol.startswith('KQ.m@'):
        return symbol

    if '.' in symbol:
        parts = symbol.split('.', 1)
        exchange, rest = parts[0], parts[1]
        if re.search(r'\d', rest):
            # CZCE 用3位后缀(YMM), 若带4位(YYMM)则自动截取
            if exchange == 'CZCE':
                m_czce = re.match(r'^([a-zA-Z]+)(\d{4})$', rest)
                if m_czce:
                    rest = m_czce.group(1) + m_czce.group(2)[1:]
            return f"{exchange}.{rest}"            # 指定合约
        # SHFE.rb → 按 end_date 定合约
        if end_date:
            suffix = _contract_suffix(end_date, exchange)
            return f"{exchange}.{rest}{suffix}"
        return f"KQ.m@{symbol}"

    # 无点号: 简写
    m = re.match(r'^([a-zA-Z]+)(\d*)$', symbol)
    if not m:
        return symbol
    product, num = m.group(1), m.group(2)
    exchange = (EXCHANGE_MAP.get(product)
                or EXCHANGE_MAP.get(product.lower())
                or EXCHANGE_MAP.get(product.upper()))
    if not exchange:
        return symbol

    if exchange in ('CZCE', 'CFFEX'):
        product = product.upper()
    else:
        product = product.lower()

    if num:
        # CZCE 用3位后缀(YMM), 若用户输入4位(YYMM)则自动截取
        if exchange == 'CZCE' and len(num) == 4:
            num = num[1:]                            # 2601 → 601
        return f"{exchange}.{product}{num}"       # rb2501 → SHFE.rb2501
    # 按 end_date 定合约
    if end_date:
        suffix = _contract_suffix(end_date, exchange)
        return f"{exchange}.{product}{suffix}"
    return f"KQ.m@{exchange}.{product}"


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
    大级别趋势判断 (PDF P52: "小级别服从大级别")

    优先级:
      ① 周线+日线共振 → 最强信号
      ② 日线双确认(趋势+EMA同向) → 日线趋势明确, 足以定方向
      ③ 日线笔结构确认: 出通道后反靠不破前低/前高
         (日线级别趋势反转信号, 不依赖周线)
      ④ 周线有方向 + 日线至少一个维度同向 → 降级参考
      ⑤ 日线EMA有方向 + 周线不反向 → 弱方向信号
         (周线中性时, 日线EMA至少能给出方向参考)
    """
    dt = daily_result['trend']
    de = daily_result['ema_trend']

    # 日线双确认: 趋势方向+EMA方向一致
    daily_confirmed = 0
    if dt > 0 and de > 0:
        daily_confirmed = 1
    elif dt < 0 and de < 0:
        daily_confirmed = -1

    # ① 周线+日线共振 → 最强信号
    if weekly_trend > 0 and daily_confirmed > 0:
        return 1
    if weekly_trend < 0 and daily_confirmed < 0:
        return -1

    # ② 日线双确认足以定趋势 (即使周线不同向或中性)
    if daily_confirmed != 0:
        return daily_confirmed

    # ③ 日线笔结构: 反靠不破前低/前高 → 日线级别趋势反转
    #    出通道(离开中枢) → 反靠(回踩) → 不破前低(后底高于前底) = 多头结构
    #    出通道(离开中枢) → 反靠(回抽) → 不破前高(后顶低于前顶) = 空头结构
    strokes = daily_result.get('strokes', [])
    if len(strokes) >= 4:
        bots = [s for s in strokes[-8:] if s[1] == 'bot']
        tops = [s for s in strokes[-8:] if s[1] == 'top']

        if len(bots) >= 2 and bots[-1][2] > bots[-2][2]:
            # 后底高于前底(不破前低) → 多头反转结构
            if dt > 0 or de > 0:
                return 1
        if len(tops) >= 2 and tops[-1][2] < tops[-2][2]:
            # 后顶低于前顶(不破前高) → 空头反转结构
            if dt < 0 or de < 0:
                return -1

    # ④ 周线有方向 + 日线至少一个维度同向
    if weekly_trend != 0:
        if dt == weekly_trend or de == weekly_trend:
            return weekly_trend

    # ⑤ 日线EMA有明确方向 + 周线不反向 → 弱方向信号
    #    场景: 周线中性(价格接近EMA10), 但日线EMA已明确偏空/偏多
    if de != 0 and weekly_trend != -de:
        return de

    return 0


def get_breakout_signal_1h(result_1h, big_trend, price):
    """
    1H突破信号检测:
    1. 箱体突破: 价格突破最近中枢的ZG(做多)或ZD(做空)
    2. 通道突破: 价格突破笔构成的通道上/下轨
    方向必须与big_trend一致
    返回: (signal, name, breakout_level)
    """
    strokes = result_1h['strokes']
    centers = result_1h['centers']

    if len(strokes) < 4:
        return 0, "", 0.0

    # EMA方向过滤: 不与大趋势矛盾
    if big_trend > 0 and result_1h['ema_trend'] < 0:
        return 0, "", 0.0
    if big_trend < 0 and result_1h['ema_trend'] > 0:
        return 0, "", 0.0

    # 必须有中枢
    if len(centers) < 1:
        return 0, "", 0.0

    # --- 通道突破(空仓时优先 — 通道更近先触发) ---
    ch_low, ch_high = get_15m_channel(result_1h)  # 复用: 取笔端点做通道
    if big_trend > 0 and ch_high is not None and price > ch_high:
        return 1, f"通道突破(>{ch_high:.1f})", ch_high
    if big_trend < 0 and ch_low is not None and price < ch_low:
        return -1, f"通道突破(<{ch_low:.1f})", ch_low

    # --- 箱体突破(备选/加仓用) ---
    last_center = centers[-1]
    zg = last_center['zg']
    zd = last_center['zd']

    if big_trend > 0 and price > zg:
        return 1, f"箱体突破(>{zg:.1f})", zg
    if big_trend < 0 and price < zd:
        return -1, f"箱体突破(<{zd:.1f})", zd

    return 0, "", 0.0


def confirm_pullback_15m(result_15m, signal_dir, breakout_level):
    """
    15min反靠确认:
    - 做多: 价格回落到 breakout_level 附近(±PULLBACK_NEAR_PCT)
            且出现底分型(止跌确认)
    - 做空: 价格反弹到 breakout_level 附近
            且出现顶分型(止涨确认)
    额外: 检查笔结构 — 做多时不破前低, 做空时不破前高
    返回: True/False
    """
    strokes = result_15m['strokes']
    if len(strokes) < 2:
        return False

    last = strokes[-1]
    fractal_price = last[2]  # 用分型价格(反靠回来的极值点)而非当前收盘价

    # 条件1: 分型方向匹配
    if signal_dir > 0 and last[1] != 'bot':
        return False
    if signal_dir < 0 and last[1] != 'top':
        return False

    # 条件2: 分型价格在 breakout_level 附近
    if breakout_level <= 0:
        return False
    if abs(fractal_price - breakout_level) / breakout_level > PULLBACK_NEAR_PCT:
        return False

    # 条件3: 笔结构 — 做多不破前低, 做空不破前高
    if signal_dir > 0:
        bots = [s for s in strokes[-8:] if s[1] == 'bot']
        if len(bots) >= 2 and bots[-1][2] < bots[-2][2]:
            return False  # 破前低
    else:
        tops = [s for s in strokes[-8:] if s[1] == 'top']
        if len(tops) >= 2 and tops[-1][2] > tops[-2][2]:
            return False  # 破前高

    return True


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

def run_backtest(symbol=None, start_date=None, end_date=None, on_event=None, stop_flag=None):
    """
    运行回测。

    参数:
        symbol: 合约代码, 支持简写(如 rb2501) 或完整格式(如 SHFE.rb2501)
        start_date: 回测开始日期 (date对象), 默认使用全局 START_DATE
        end_date: 回测结束日期 (date对象), 默认使用全局 END_DATE
        on_event: 回调函数, 用于推送事件到Web UI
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
        """获取当前15分钟K线的时间字符串(精确到秒)"""
        try:
            ts = kl_15m['datetime'].iloc[-1]
            if isinstance(ts, (int, float)):
                return dt_cls.fromtimestamp(ts / 1e9).strftime('%Y-%m-%d %H:%M:%S')
            return str(ts)[:19]
        except Exception:
            return ''

    log("=" * 60)
    log("  缠论「箱体/通道突破反靠」回测策略")
    log("=" * 60)
    log(f"  品种:       {symbol or SYMBOL}")
    log(f"  交易合约:   {sym}")
    log(f"  大级别:     周线EMA方向 + 日线缠论(中枢/走势/背驰)")
    log(f"  信号级别:   1小时箱体/通道突破检测")
    log(f"  操作级别:   15分钟反靠确认入场 + 结构破坏出场(先减后平)")
    log(f"  安全网:     {HARD_STOP_PCT}%硬止损 | 大级别趋势反转平仓")
    log(f"  回测区间:   {sd} ~ {ed}")

    api = TqApi(
        backtest=TqBacktest(start_dt=sd, end_dt=ed),
        auth=TqAuth("charon123456", "zn199608")
    )

    # 订阅K线
    try:
        kl_weekly = api.get_kline_serial(sym, WEEKLY_PERIOD, WEEKLY_KLINE_COUNT)
        has_weekly = True
    except Exception:
        kl_weekly = None
        has_weekly = False
        log("  [周线订阅失败, 仅用日线判断趋势]")

    kl_daily = api.get_kline_serial(sym, DAILY_PERIOD, KLINE_COUNT)
    kl_1h    = api.get_kline_serial(sym, SIGNAL_PERIOD, KLINE_COUNT)
    kl_15m   = api.get_kline_serial(sym, ENTRY_PERIOD, KLINE_COUNT)

    account    = api.get_account()
    quote      = api.get_quote(sym)
    target_pos = TargetPosTask(api, sym)

    # 初始化: 等待第一次数据到达, 确认主力合约
    api.wait_update()

    # 记录初始权益
    init_balance = float(account.balance)
    log(f"  初始权益:   {init_balance:,.2f}")
    log(f"  仓位比例:   {POS_RISK_RATIO*100:.0f}% 权益/每笔")
    log("=" * 60)
    emit({'type': 'init', 'balance': round(init_balance, 2)})

    # ---- 策略状态 ----
    direction    = 0
    entry_price  = 0.0
    entry_name   = ""
    cooldown     = 0
    hold_bars    = 0
    cur_lots     = 0              # 当前开仓手数(动态计算)
    breakout_level = 0.0          # 突破价位(用于反靠确认和出场参考)

    # 分阶段建仓/减仓状态
    has_added       = False       # 是否已加仓(防止多次加)
    reduced         = False       # 是否已减仓(15min结构破时平一半)
    add_lots        = 0           # 加仓手数
    structure_stop  = 0.0         # 结构止损位

    # 1H信号状态
    pending_signal         = 0
    pending_name           = ""
    pending_expire         = 0
    pending_breakout_level = 0.0  # 暂存1H信号的突破位
    last_signal_stroke_idx = -1

    # 突破记忆: 过期信号的突破位, 用于延迟反靠入场
    saved_breakouts = []          # [(direction, level, name)]

    trade_log = []
    all_trades = []   # 所有操作记录(开/减/加/平), 用于导出Excel
    last_big_trend = 0  # 用于检测大级别趋势变化并记录日志

    def close_position(exit_type, cur_price):
        nonlocal direction, entry_price, entry_name, cooldown, hold_bars
        nonlocal breakout_level, pending_signal, cur_lots
        nonlocal has_added, reduced, add_lots, structure_stop
        nonlocal saved_breakouts

        pnl = (cur_price - entry_price) / entry_price * 100 * direction
        remaining = cur_lots

        target_pos.set_target_volume(0)
        tag = '多' if direction > 0 else '空'
        msg = (f"  [平{tag}] {exit_type} | {entry_price:.1f}->{cur_price:.1f} | "
               f"{remaining}手 | 盈亏:{pnl:+.2f}% | [{entry_name}]")
        log(msg)

        trade_log.append((exit_type, direction, entry_price, cur_price, pnl, entry_name, remaining, float(account.balance)))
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
        cooldown = COOLDOWN_BARS; hold_bars = 0
        breakout_level = 0; pending_signal = 0
        cur_lots = 0
        has_added = False; reduced = False; add_lots = 0; structure_stop = 0
        saved_breakouts = []

    def reduce_position(reason, cur_price):
        """减仓: 平掉一半仓位"""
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

    def simple_fractal_confirm(result_15m, sig_dir):
        """加仓用简易分型确认: 只需最后一笔分型方向匹配, 无需反靠到突破位"""
        strokes = result_15m['strokes']
        if len(strokes) < 2:
            return False
        last = strokes[-1]
        if sig_dir > 0 and last[1] == 'bot':
            return True
        if sig_dir < 0 and last[1] == 'top':
            return True
        return False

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

            # ======== 第1步: 大级别趋势判断 — "看大" ========
            # 周线定宏观方向, 日线做趋势确认
            # 结果: big_trend = 1(多)/-1(空)/0(观望)
            # big_trend=0 时不会产生任何信号, 策略空仓等待
            wt = get_weekly_trend(kl_weekly) if has_weekly else 0
            daily_result = analyze(kl_daily, MIN_BI_BARS, 30)
            big_trend = get_big_trend(wt, daily_result)

            # 大级别趋势变化时记录日志
            if big_trend != last_big_trend:
                log(f"  [趋势] {trend_map.get(last_big_trend, '?')}->{trend_map[big_trend]}"
                    f" | 周{trend_map[wt]} 日{daily_result['trend_name']}"
                    f" (EMA:{'+' if daily_result['ema_trend']>0 else '-' if daily_result['ema_trend']<0 else '0'})"
                    f" | 价格:{price:.1f} | {bar_time()}")
                last_big_trend = big_trend

            # ======== 第2步: 持仓管理 — 跟踪出场 ========
            # 已有持仓时, 按优先级检查平仓条件:
            #   硬止损(5%) > 趋势反转 > 结构止损 > 结构破坏(15min减仓+1H全平)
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

                # ---- 结构止损 ----
                if hold_bars >= MIN_HOLD_BARS and structure_stop > 0:
                    if direction > 0 and price < structure_stop:
                        close_position('结构止损', price)
                        continue
                    elif direction < 0 and price > structure_stop:
                        close_position('结构止损', price)
                        continue

                # ---- 结构破坏出场 (先减后平) ----
                if hold_bars >= MIN_HOLD_BARS:
                    r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                    r15 = analyze(kl_15m, MIN_BI_BARS_15, 15)

                    if direction < 0:  # 空头
                        # 15min破前高 → 减仓 (需显著: 后顶超过前顶至少REDUCE_MIN_PCT)
                        tops_15 = [s for s in r15['strokes'][-8:] if s[1] == 'top']
                        if not reduced and len(tops_15) >= 2:
                            diff_pct = (tops_15[-1][2] - tops_15[-2][2]) / tops_15[-2][2]
                            if diff_pct > REDUCE_MIN_PCT:
                                reduce_position('15min破前高', price)

                        # 1H破前高 → 全平
                        tops_1h = [s for s in r1h['strokes'][-8:] if s[1] == 'top']
                        if len(tops_1h) >= 2 and tops_1h[-1][2] > tops_1h[-2][2]:
                            close_position('1H破前高', price)
                            continue

                    elif direction > 0:  # 多头
                        # 15min破前低 → 减仓 (需显著: 后底低于前底至少REDUCE_MIN_PCT)
                        bots_15 = [s for s in r15['strokes'][-8:] if s[1] == 'bot']
                        if not reduced and len(bots_15) >= 2:
                            diff_pct = (bots_15[-2][2] - bots_15[-1][2]) / bots_15[-2][2]
                            if diff_pct > REDUCE_MIN_PCT:
                                reduce_position('15min破前低', price)

                        # 1H破前低 → 全平
                        bots_1h = [s for s in r1h['strokes'][-8:] if s[1] == 'bot']
                        if len(bots_1h) >= 2 and bots_1h[-1][2] < bots_1h[-2][2]:
                            close_position('1H破前低', price)
                            continue

            # ======== 第2.5步: 持仓加仓检测 ========
            # 持仓中检测更深级别突破 → 加仓(只加一次)
            if direction != 0 and not has_added and hold_bars >= MIN_HOLD_BARS:
                r1h_add = analyze(kl_1h, MIN_BI_BARS, 30)
                signal_add, name_add, bl_add = get_breakout_signal_1h(r1h_add, big_trend, price)
                # 只接受同方向、更深的突破: 做空时bl_add < breakout_level, 做多时bl_add > breakout_level
                further = False
                if signal_add == direction:
                    if direction > 0 and bl_add > breakout_level:
                        further = True
                    elif direction < 0 and bl_add < breakout_level:
                        further = True
                if further:
                    r15_add = analyze(kl_15m, MIN_BI_BARS_15, 15)
                    if simple_fractal_confirm(r15_add, direction):
                        margin = quote.margin if quote.margin > 0 else price * 10 * 0.1
                        add_lots = max(1, int(account.balance * POS_RISK_RATIO / margin))
                        cur_lots += add_lots
                        breakout_level = bl_add  # 更新突破位到更深位
                        has_added = True
                        # 更新结构止损到新突破位
                        if direction > 0:
                            structure_stop = bl_add * (1 - STRUCTURE_STOP_PCT)
                        else:
                            structure_stop = bl_add * (1 + STRUCTURE_STOP_PCT)
                        vol = cur_lots if direction > 0 else -cur_lots
                        target_pos.set_target_volume(vol)
                        tag = '多' if direction > 0 else '空'
                        log(f"  [加{tag}] +{add_lots}手 [{name_add}] | "
                            f"共{cur_lots}手 | 价格:{price:.1f} | 新突破位:{bl_add:.1f}")
                        all_trades.append({
                            '时间': bar_time(), '操作': '加仓', '方向': tag,
                            '信号': name_add, '手数': add_lots,
                            '价格': round(price, 2), '盈亏%': None,
                            '说明': f"加仓+{add_lots}手 共{cur_lots}手 | 新突破位:{bl_add:.1f}",
                            '当前持仓': cur_lots,
                        })
                        emit({
                            'type': 'trade_open', 'dir': direction,
                            'price': round(price, 1), 'signal': name_add,
                            'trend': trend_map[big_trend],
                            'lots': add_lots, 'cur_pos': cur_lots, 'time': bar_time(),
                        })

            # ======== 第3步: 1H突破信号检测 — "做小" ========
            # 空仓且无挂起信号时, 在1小时级别检测箱体/通道突破
            # 大趋势向上 → 检测向上突破; 向下 → 检测向下突破
            # big_trend=0 时此步骤被跳过(get_breakout_signal_1h直接返回0)
            if direction == 0 and pending_signal == 0:
                r1h = analyze(kl_1h, MIN_BI_BARS, 30)
                signal, name, bl = get_breakout_signal_1h(r1h, big_trend, price)
                if signal != 0:
                    cur_idx = r1h['strokes'][-1][0] if r1h['strokes'] else -1
                    if cur_idx != last_signal_stroke_idx:
                        pending_signal = signal
                        pending_name = name
                        pending_expire = SIGNAL_EXPIRE
                        pending_breakout_level = bl
                        last_signal_stroke_idx = cur_idx
                        log(f"  ... 1H信号: [{name}] | 大级别:{trend_map[big_trend]}"
                            f" (周{trend_map[wt]} 日{daily_result['trend_name']})"
                            f" | 等待15min反靠确认...")

            # ======== 第4步: 15分钟反靠确认入场 ========
            # 1H突破信号产生后, 等待15分钟价格反靠到突破位附近
            # 做多等底分型+不破前低, 做空等顶分型+不破前高
            # 信号在SIGNAL_EXPIRE根15min内未确认则作废
            if direction == 0 and pending_signal != 0:
                r15 = analyze(kl_15m, MIN_BI_BARS_15, 15)
                if confirm_pullback_15m(r15, pending_signal, pending_breakout_level):
                    # 动态计算开仓手数: 权益 × 风险比例 / 每手保证金
                    margin = quote.margin if quote.margin > 0 else price * 10 * 0.1
                    cur_lots = max(1, int(account.balance * POS_RISK_RATIO / margin))
                    breakout_level = pending_breakout_level

                    # 设置结构止损
                    if pending_signal > 0:
                        structure_stop = breakout_level * (1 - STRUCTURE_STOP_PCT)
                    else:
                        structure_stop = breakout_level * (1 + STRUCTURE_STOP_PCT)

                    vol = cur_lots if pending_signal > 0 else -cur_lots
                    target_pos.set_target_volume(vol)
                    direction = pending_signal
                    entry_price = price
                    entry_name = pending_name
                    hold_bars = 0

                    tag = '>> 做多' if direction > 0 else '<< 做空'
                    log(f"  {tag} {cur_lots}手 [{pending_name}] | "
                        f"15min反靠确认 | 大级别:{trend_map[big_trend]} | "
                        f"价格:{price:.1f} | 突破位:{breakout_level:.1f} | "
                        f"权益:{account.balance:,.0f} | 保证金/手:{margin:,.0f}")
                    emit({
                        'type': 'trade_open', 'dir': direction,
                        'price': round(price, 1), 'signal': pending_name,
                        'trend': trend_map[big_trend],
                        'lots': cur_lots, 'cur_pos': cur_lots, 'time': bar_time(),
                    })
                    all_trades.append({
                        '时间': bar_time(), '操作': '开仓', '方向': '多' if direction > 0 else '空',
                        '信号': pending_name, '手数': cur_lots,
                        '价格': round(price, 2), '盈亏%': None,
                        '说明': f"大级别:{trend_map[big_trend]} | 突破位:{breakout_level:.1f}",
                        '当前持仓': cur_lots,
                    })
                    pending_signal = 0
                else:
                    pending_expire -= 1
                    if pending_expire <= 0:
                        # 信号过期, 但记住突破位 — 后续反靠仍可入场
                        saved_breakouts.append((pending_signal, pending_breakout_level, pending_name))
                        saved_breakouts[:] = saved_breakouts[-3:]  # 只保留最近3个
                        log(f"  ... 信号过期, 记住突破位: [{pending_name}] @ {pending_breakout_level:.1f}")
                        pending_signal = 0

            # ======== 第4.5步: 过期突破位反靠入场 ========
            # 历史突破位仍有效: 如果价格反靠到过期突破位附近, 15min确认后仍可入场
            if direction == 0 and pending_signal == 0 and saved_breakouts:
                # 清理方向不符的记忆
                saved_breakouts[:] = [(d, l, n) for d, l, n in saved_breakouts if d == big_trend]
                if saved_breakouts:
                    r15_saved = analyze(kl_15m, MIN_BI_BARS_15, 15)
                    for sb_dir, sb_level, sb_name in saved_breakouts:
                        if confirm_pullback_15m(r15_saved, sb_dir, sb_level):
                            # 过期突破位反靠确认, 入场!
                            margin = quote.margin if quote.margin > 0 else price * 10 * 0.1
                            cur_lots = max(1, int(account.balance * POS_RISK_RATIO / margin))
                            breakout_level = sb_level

                            if sb_dir > 0:
                                structure_stop = sb_level * (1 - STRUCTURE_STOP_PCT)
                            else:
                                structure_stop = sb_level * (1 + STRUCTURE_STOP_PCT)

                            vol = cur_lots if sb_dir > 0 else -cur_lots
                            target_pos.set_target_volume(vol)
                            direction = sb_dir
                            entry_price = price
                            entry_name = sb_name
                            hold_bars = 0

                            tag = '>> 做多' if direction > 0 else '<< 做空'
                            log(f"  {tag} {cur_lots}手 [{sb_name}] | "
                                f"过期突破位反靠确认 | 大级别:{trend_map[big_trend]} | "
                                f"价格:{price:.1f} | 突破位:{sb_level:.1f}")
                            emit({
                                'type': 'trade_open', 'dir': direction,
                                'price': round(price, 1), 'signal': sb_name,
                                'trend': trend_map[big_trend],
                                'lots': cur_lots, 'cur_pos': cur_lots, 'time': bar_time(),
                            })
                            all_trades.append({
                                '时间': bar_time(), '操作': '开仓', '方向': '多' if direction > 0 else '空',
                                '信号': sb_name, '手数': cur_lots,
                                '价格': round(price, 2), '盈亏%': None,
                                '说明': f"过期突破位反靠 | 大级别:{trend_map[big_trend]} | 突破位:{sb_level:.1f}",
                                '当前持仓': cur_lots,
                            })
                            saved_breakouts.clear()
                            break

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

            # 累计收益: 基于实际账户权益变动 (非事件pnl%求和)
            total_pnl = (float(account.balance) - init_balance) / init_balance * 100

            # 收益曲线: 每个事件时刻的实际账户收益率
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
            # 构造文件名: 回测结果_品种_起止日期.xlsx
            sym_tag = sym.replace('.', '_').replace('@', '')
            xlsx_name = f"回测结果_{sym_tag}_{sd}_{ed}_{dt_cls.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
            xlsx_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', STRATEGY_NAME)
            os.makedirs(xlsx_dir, exist_ok=True)
            xlsx_path = os.path.join(xlsx_dir, xlsx_name)

            with pd.ExcelWriter(xlsx_path, engine='openpyxl') as writer:
                # Sheet1: 交易记录
                if all_trades:
                    df_trades = pd.DataFrame(all_trades,
                                             columns=['时间', '操作', '方向', '信号', '手数', '价格', '盈亏%', '当前持仓', '说明'])
                    df_trades.index = range(1, len(df_trades) + 1)
                    df_trades.index.name = '#'
                    df_trades.to_excel(writer, sheet_name='交易记录')
                else:
                    pd.DataFrame({'提示': ['无交易记录']}).to_excel(writer, sheet_name='交易记录', index=False)

                # Sheet2: 统计摘要
                summary = {
                    '品种': [sym],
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
                pd.DataFrame(summary).to_excel(writer, sheet_name='统计摘要', index=False)

                # Sheet3: 平仓明细 (仅平仓记录, 方便分析)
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
