"""
缠论回测 Web UI — Flask 后端
SSE 实时推送回测事件到浏览器
"""

import json
import math
import queue
import threading

import numpy as np
from flask import Flask, Response, render_template, jsonify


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

from chan_look_big_trade_small import run_backtest

app = Flask(__name__)

# 全局状态: 同时只允许一个回测运行
_lock = threading.Lock()
_running = False
_stop = False


@app.route("/")
def index():
    return render_template("index.html")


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

    def on_event(evt):
        q.put(evt)

    def stop_flag():
        return _stop

    def backtest_worker():
        global _running
        try:
            run_backtest(on_event=on_event, stop_flag=stop_flag)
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
