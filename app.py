# -*- coding: utf-8 -*-
"""
抖音音频蒸馏助手 - Flask 主程序

项目定位：纯本地、零抓取、全流程的音频内容处理工具
- 录制手机播放的音频（scrcpy）
- 自动语音转文字（faster-whisper）
- 人工纠正
- AI 信息蒸馏（Ollama）
- 生成结构化知识产物

启动方式：
    python app.py
    或双击 start_server.bat

API 接口总览：
    系统：
        GET  /                              返回前端页面
        GET  /api/health                    健康检查
        GET  /api/status                    系统状态
        POST /api/root/select               弹出文件夹选择对话框
        GET  /api/root/select/result        获取选择结果（轮询）
        POST /api/root/set                  设置根目录
        GET  /api/root/refresh              刷新状态缓存
        GET  /api/logs                      获取日志
        POST /api/logs/clear                清空日志
        POST /api/ollama/pull               拉取 Ollama 模型
    录制：
        GET  /api/recording/status          录制状态
        POST /api/recording/start           开始录制
        POST /api/recording/stop            停止录制
        GET  /api/recording/clips           片段列表
        POST /api/recording/clips/delete    删除片段
        POST /api/recording/clips/merge     合并片段
        GET  /api/recording/transcription/progress  转录进度
        POST /api/recording/transcription/retry     重试转录
        GET  /api/recording/next-number     起始编号
    纠正：
        GET  /api/correction/list           纠正片段列表
        GET  /api/correction/load/<id>      加载文本
        POST /api/correction/save           保存纠正
        GET  /api/correction/audio/<id>     获取音频
    蒸馏：
        GET  /api/distillation/list         蒸馏片段列表
        POST /api/distillation/output_dir/set  设置存放目录
        POST /api/distillation/start        开始蒸馏
        POST /api/distillation/continue     继续蒸馏
        POST /api/distillation/stop         停止蒸馏
        GET  /api/distillation/progress     蒸馏进度
        GET  /api/distillation/result/<id>  蒸馏结果
        POST /api/distillation/retry        重试蒸馏
        GET  /api/distillation/prompt       提示词模板
"""
import os
import webbrowser
import threading

from flask import Flask, render_template, jsonify

import config
from routes import system_routes, recording_routes, correction_routes, distillation_routes
from services import health_service, state_service
from utils.logger import log_info, log_success, log_error


def create_app():
    """创建并配置 Flask 应用"""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config["JSON_AS_ASCII"] = False

    # 注册蓝图
    app.register_blueprint(system_routes.system_bp)
    app.register_blueprint(recording_routes.recording_bp)
    app.register_blueprint(correction_routes.correction_bp)
    app.register_blueprint(distillation_routes.distillation_bp)

    # 主页路由
    @app.route("/")
    def index():
        return render_template("index.html")

    # 全局错误处理
    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"success": False, "error": "接口不存在"}), 404

    @app.errorhandler(500)
    def server_error(e):
        return jsonify({"success": False, "error": "服务器内部错误"}), 500

    return app


def main():
    """主入口"""
    app = create_app()

    # 启动健康检查守护线程
    health_service.start_health_check_loop()

    # 预加载 distiller 模块（检测是否存在）
    try:
        from services import distillation_service
        distillation_service.is_distiller_loaded()
    except Exception as e:
        log_error(f"启动时加载 distiller 失败: {e}")

    log_success(f"抖音音频蒸馏助手已启动：http://{config.HOST}:{config.PORT}")

    # 延迟打开浏览器
    def _open_browser():
        import time
        time.sleep(1.5)
        webbrowser.open(f"http://{config.HOST}:{config.PORT}")

    threading.Thread(target=_open_browser, daemon=True).start()

    # 启动 Flask 服务
    app.run(
        host=config.HOST,
        port=config.PORT,
        debug=config.DEBUG,
        threaded=True,  # 支持并发请求
        use_reloader=False,  # 关闭 reloader 避免重复启动后台线程
    )


if __name__ == "__main__":
    main()
