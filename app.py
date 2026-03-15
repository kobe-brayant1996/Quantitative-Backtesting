"""
缠论回测 Web UI — Flask 后端
SSE 实时推送回测事件到浏览器
"""

import importlib
import json
import math
import os
import queue
import re
import threading
from datetime import date, datetime

import numpy as np
from flask import Flask, Response, render_template, jsonify, request


class NumpyEncoder(json.JSONEncoder):
    """Handle numpy types that default json.dumps can't serialize."""
    def default(self, obj):
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            v = float(obj)
            if math.isnan(v) or math.isinf(v):
                return 0
            return v
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        return super().default(obj)


app = Flask(__name__)

# 全局状态: 同时只允许一个回测运行
_lock = threading.Lock()
_running = False
_stop = False


def discover_strategies():
    """扫描项目根目录 .py 文件, 正则匹配 STRATEGY_NAME = "xxx", 返回 {module_name: display_name}"""
    strategies = {}
    root = os.path.dirname(os.path.abspath(__file__))
    pattern = re.compile(r'^STRATEGY_NAME\s*=\s*["\'](.+?)["\']', re.MULTILINE)
    for fname in os.listdir(root):
        if not fname.endswith('.py') or fname.startswith('_') or fname == 'app.py':
            continue
        fpath = os.path.join(root, fname)
        try:
            with open(fpath, 'r', encoding='utf-8') as f:
                content = f.read(16384)
            m = pattern.search(content)
            if m:
                module_name = fname[:-3]  # strip .py
                strategies[module_name] = m.group(1)
        except Exception:
            continue
    return strategies


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/strategies")
def strategies():
    """返回可用策略列表"""
    return jsonify(discover_strategies())


@app.route("/run")
def run():
    """SSE 流: 启动回测并实时推送事件"""
    global _running, _stop

    with _lock:
        if _running:
            return jsonify({"error": "回测已在运行中"}), 409
        _running = True
        _stop = False

    q = queue.Queue()
    symbol = request.args.get('symbol')
    strategy = request.args.get('strategy', '')

    # 动态加载策略模块
    strats = discover_strategies()
    if strategy not in strats:
        _running = False
        return jsonify({"error": f"未知策略: {strategy}"}), 400
    try:
        mod = importlib.import_module(strategy)
        importlib.reload(mod)
        run_backtest = mod.run_backtest
    except Exception as e:
        _running = False
        return jsonify({"error": f"加载策略失败: {e}"}), 500

    # 解析日期范围
    start_date = None
    end_date = None
    sd_str = request.args.get('start_date')
    ed_str = request.args.get('end_date')
    if sd_str:
        try:
            start_date = datetime.strptime(sd_str, '%Y-%m-%d').date()
        except ValueError:
            pass
    if ed_str:
        try:
            end_date = datetime.strptime(ed_str, '%Y-%m-%d').date()
        except ValueError:
            pass

    def on_event(evt):
        q.put(evt)

    def stop_flag():
        return _stop

    def backtest_worker():
        global _running
        try:
            run_backtest(symbol=symbol, start_date=start_date, end_date=end_date,
                         on_event=on_event, stop_flag=stop_flag)
        except Exception as e:
            q.put({"type": "log", "msg": f"  [错误] {e}"})
            q.put({"type": "complete"})
        finally:
            q.put(None)  # sentinel
            _running = False

    t = threading.Thread(target=backtest_worker, daemon=True)
    t.start()

    def generate():
        while True:
            try:
                evt = q.get(timeout=60)
            except queue.Empty:
                # keep-alive
                yield ":\n\n"
                continue

            if evt is None:
                break

            yield f"data: {json.dumps(evt, ensure_ascii=False, cls=NumpyEncoder)}\n\n"

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


@app.route("/stop")
def stop():
    global _stop
    _stop = True
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=False, threaded=True, port=5001)
