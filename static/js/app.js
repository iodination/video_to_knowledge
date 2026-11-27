/**
 * 应用主入口
 * - 初始化所有模块
 * - Tab 切换逻辑
 * - 全局状态管理（根目录、健康状态）
 */
const App = {
    rootPath: null,
    healthStatus: null,
    _currentTab: 'recording',

    async init() {
        Log.init();

        // 初始化各模块
        Recording.init();
        Correction.init();
        Distillation.init();

        // 绑定 Tab 切换
        Utils.$$('.tab').forEach(tab => {
            tab.addEventListener('click', () => this.switchTab(tab.dataset.tab));
        });

        // 绑定根目录选择
        Utils.$('#btnBrowse').addEventListener('click', () => this.browseRoot());
        Utils.$('#btnRefresh').addEventListener('click', () => this.refreshAll());

        // 绑定清空日志
        Utils.$('#btnClearLog').addEventListener('click', () => this.clearLogs());

        // 加载系统状态
        await this.loadStatus();
        await this.refreshHealth();
        await Log.loadFromServer();

        // 启动全局轮询
        Polling.start('health-check');
        Polling.start('logs');

        // 默认进入录制分割 Tab
        this.switchTab('recording');

        Log.info('应用已初始化');
    },

    /**
     * 加载系统状态
     */
    async loadStatus() {
        try {
            const data = await Api.getStatus();
            if (data.success) {
                this.rootPath = data.root_path;
                Utils.$('#rootPath').value = data.root_path || '';
                if (data.root_path) {
                    Utils.$('#correctionRootPath').textContent = data.root_path;
                    Utils.$('#distillRootPath').textContent = data.root_path;
                }
            }
        } catch (e) {
            Log.error('加载系统状态失败: ' + e.message);
        }
    },

    /**
     * 浏览选择根目录
     */
    async browseRoot() {
        try {
            await Api.selectRoot();
            Utils.showToast('请在弹出的对话框中选择根目录', 'info');
            // 轮询获取结果
            for (let i = 0; i < 60; i++) {
                await new Promise(r => setTimeout(r, 1000));
                const data = await Api.getSelectResult();
                if (data.status === 'done' && data.root_path) {
                    await this.setRoot(data.root_path);
                    return;
                }
                if (data.status === 'cancelled') {
                    Utils.showToast('已取消选择', 'info');
                    return;
                }
            }
            Utils.showToast('选择超时', 'warning');
        } catch (e) {
            Utils.showToast('选择根目录失败: ' + e.message, 'error');
        }
    },

    /**
     * 检查路径是否包含非 ASCII 字符（中文等）
     * scrcpy / ffmpeg 等中间件在 Windows 下对中文路径支持不佳，会导致录制/转码失败
     */
    _containsNonAscii(path) {
        // 匹配任何超出 ASCII 范围（0x00-0x7F）的字符
        return /[^\x00-\x7F]/.test(path);
    },

    /**
     * 设置根目录
     */
    async setRoot(path) {
        // 中文路径检测：scrcpy --record 参数无法正确处理中文路径，会导致录制失败
        if (this._containsNonAscii(path)) {
            Log.warning(`所选根目录包含非英文字符: ${path}`);
            const confirmed = await Utils.showConfirm(
                '⚠️ 检测到根目录路径包含中文或非英文字符，可能导致 scrcpy 录制、ffmpeg 转码等中间件执行失败。\n\n' +
                '建议选择纯英文路径（如 D:\\audio_data）。\n\n' +
                '是否仍要继续使用当前路径？'
            );
            if (!confirmed) {
                Utils.showToast('已取消设置，请重新选择纯英文根目录', 'info');
                return;
            }
            Log.warning('用户已确认使用非英文路径，可能存在兼容性风险');
        }
        try {
            const data = await Api.setRoot(path);
            if (data.success) {
                this.rootPath = data.root_path;
                Utils.$('#rootPath').value = data.root_path;
                Log.success(`根目录已设置: ${data.root_path}`);
                Utils.showToast('根目录已设置', 'success');
                // 刷新所有界面
                this.refreshAll();
            } else {
                Utils.showToast(data.error || '设置失败', 'error');
            }
        } catch (e) {
            Utils.showToast('设置失败: ' + e.message, 'error');
        }
    },

    /**
     * 刷新所有数据
     */
    async refreshAll() {
        try {
            const data = await Api.refreshCache();
            if (data.success) {
                Log.info('状态缓存已刷新');
                Utils.showToast('状态已刷新', 'success');
            }
        } catch (e) {}
        await this.loadStatus();
        Recording.onTabEnter();
        Correction.onTabEnter();
        Distillation.onTabEnter();
    },

    /**
     * 刷新健康状态
     */
    async refreshHealth() {
        try {
            const data = await Api.health();
            if (data.success && data.health) {
                this.healthStatus = data.health;
                this.renderHealth();
            }
        } catch (e) {}
    },

    renderHealth() {
        if (!this.healthStatus) return;
        const map = {
            'health-scrcpy': this.healthStatus.scrcpy,
            'health-ffmpeg': this.healthStatus.ffmpeg,
            'health-whisper': this.healthStatus.whisper,
            'health-ollama': this.healthStatus.ollama,
        };
        for (const [id, info] of Object.entries(map)) {
            const el = Utils.$('#' + id);
            if (!el) continue;
            const ok = info && info.available !== false;
            el.classList.toggle('ok', ok);
            if (id === 'health-ollama' && info && info.available && !info.model_available) {
                el.classList.remove('ok');
                el.title = `Ollama 可用但模型 ${info.target_model} 未下载`;
            } else if (info && info.version) {
                el.title = `${info.version}`;
            } else if (info && info.error) {
                el.title = info.error;
            }
        }
    },

    /**
     * 清空日志
     */
    async clearLogs() {
        try {
            await Api.clearLogs();
            Log.clear();
        } catch (e) {}
    },

    /**
     * Tab 切换
     */
    async switchTab(tabName) {
        if (tabName === this._currentTab) return;

        // 离开当前 Tab（若有未保存内容提示）
        if (this._currentTab === 'correction') {
            const ok = await Correction.onTabLeave();
            if (!ok) return;  // 用户取消
        }

        // 停止当前 Tab 专属轮询
        if (this._currentTab === 'recording') {
            // 录制状态轮询保持运行（后台进程需要监控）
        }

        // 隐藏所有 view，显示目标 view
        Utils.$$('.view').forEach(v => v.classList.remove('active'));
        Utils.$$('.tab').forEach(t => t.classList.remove('active'));
        Utils.$(`#view-${tabName}`).classList.add('active');
        Utils.$(`.tab[data-tab="${tabName}"]`).classList.add('active');

        this._currentTab = tabName;

        // 进入新 Tab
        if (tabName === 'recording') Recording.onTabEnter();
        else if (tabName === 'correction') Correction.onTabEnter();
        else if (tabName === 'distillation') Distillation.onTabEnter();
    },
};

// 启动应用
document.addEventListener('DOMContentLoaded', () => {
    App.init();
});
