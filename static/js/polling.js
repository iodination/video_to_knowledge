/**
 * 轮询管理器
 * - 全局轮询注册表，每个任务有唯一 key
 * - 切换 Tab 时停止旧 Tab 轮询，启动新 Tab 轮询
 * - 防抖：上一次请求未返回时跳过本次
 */
const Polling = {
    _tasks: {},

    /**
     * 注册轮询任务
     */
    register(key, callback, intervalMs) {
        this._tasks[key] = {
            callback,
            intervalMs,
            timer: null,
            running: false,        // 是否正在执行 callback
            active: false,         // 是否已启动
            failCount: 0,
        };
    },

    /**
     * 启动指定轮询
     */
    start(key) {
        const task = this._tasks[key];
        if (!task) return;
        if (task.active) return;  // 已启动
        task.active = true;
        task.failCount = 0;
        this._schedule(key, 0);
    },

    /**
     * 停止指定轮询
     */
    stop(key) {
        const task = this._tasks[key];
        if (!task) return;
        task.active = false;
        if (task.timer) {
            clearTimeout(task.timer);
            task.timer = null;
        }
    },

    /**
     * 停止所有轮询
     */
    stopAll() {
        Object.keys(this._tasks).forEach(key => this.stop(key));
    },

    _schedule(key, delay) {
        const task = this._tasks[key];
        if (!task || !task.active) return;
        task.timer = setTimeout(() => this._execute(key), delay);
    },

    async _execute(key) {
        const task = this._tasks[key];
        if (!task || !task.active) return;

        // 防抖：上一次未完成则跳过
        if (task.running) {
            this._schedule(key, task.intervalMs);
            return;
        }

        task.running = true;
        try {
            await task.callback();
            task.failCount = 0;
        } catch (e) {
            task.failCount++;
            if (Log) Log.error(`轮询 ${key} 失败: ${e.message}`);
            // 连续 5 次失败停止该轮询
            if (task.failCount >= 5) {
                if (Log) Log.error(`轮询 ${key} 连续失败 5 次，已停止`);
                this.stop(key);
                return;
            }
        } finally {
            task.running = false;
        }
        this._schedule(key, task.intervalMs);
    },
};

// 注册所有轮询任务
Polling.register('recording-status',        () => Recording.refreshStatus(),   2000);
Polling.register('transcription-progress',  () => Recording.refreshTranscription(), 2000);
Polling.register('correction-list',         () => Correction.refreshList(),    5000);
Polling.register('distillation-progress',   () => Distillation.refreshProgress(), 3000);
Polling.register('health-check',            () => App.refreshHealth(),         30000);
Polling.register('logs',                    () => Log.loadFromServer(),        3000);
