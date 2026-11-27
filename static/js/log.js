/**
 * 日志模块
 * - 四个级别：info(蓝) / success(绿) / warning(橙) / error(红)
 * - 自动滚动到底部
 * - 最多显示 500 条
 */
const MAX_LOG_LINES = 500;

const Log = {
    _container: null,

    init() {
        this._container = Utils.$('#logContent');
    },

    _append(level, message) {
        if (!this._container) this.init();
        const line = document.createElement('div');
        line.className = `log-line ${level}`;
        line.innerHTML = `<span class="log-time">[${Utils.now()}]</span>${Utils.escapeHtml(message)}`;
        this._container.appendChild(line);

        // 限制最大行数
        while (this._container.children.length > MAX_LOG_LINES) {
            this._container.removeChild(this._container.firstChild);
        }

        // 自动滚动到底部
        this._container.scrollTop = this._container.scrollHeight;
    },

    info(message)    { this._append('info', message); },
    success(message) { this._append('success', message); },
    warning(message) { this._append('warning', message); },
    error(message)   { this._append('error', message); },

    /**
     * 从后端加载日志并渲染
     */
    async loadFromServer() {
        try {
            const data = await Api.getLogs();
            if (data.success && data.logs) {
                if (!this._container) this.init();
                this._container.innerHTML = '';
                data.logs.forEach(entry => {
                    const line = document.createElement('div');
                    line.className = `log-line ${entry.level}`;
                    line.innerHTML = `<span class="log-time">[${entry.time}]</span>${Utils.escapeHtml(entry.message)}`;
                    this._container.appendChild(line);
                });
                this._container.scrollTop = this._container.scrollHeight;
            }
        } catch (e) {
            console.error('加载日志失败', e);
        }
    },

    clear() {
        if (this._container) this._container.innerHTML = '';
    },
};
