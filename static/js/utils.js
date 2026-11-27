/**
 * 工具函数模块
 * - 状态图标映射
 * - 时间格式化
 * - DOM 辅助
 * - 确认对话框 / Toast
 */

// 状态映射表（与后端 state 枚举对应）
const STATE_MAP = {
    0:  { icon: '⏸', text: '待录制',   color: 'muted'   },
    1:  { icon: '●', text: '录制中',   color: 'success' },
    2:  { icon: '📄', text: '已转录',   color: 'info'    },
    3:  { icon: '✅', text: '已纠正',   color: 'success' },
    4:  { icon: '🔒', text: '已蒸馏',   color: 'muted'   },
    5:  { icon: '🔒', text: '已冻结',   color: 'muted'   },
    6:  { icon: '⏳', text: '转录中',   color: 'warning' },
    7:  { icon: '⏳', text: '蒸馏中',   color: 'warning' },
    8:  { icon: '❌', text: '失败',     color: 'error'   },
    '-1': { icon: '❌', text: '异常',   color: 'error'   },
};

const Utils = {
    /**
     * 获取状态信息
     */
    getStateInfo(state) {
        return STATE_MAP[state] || STATE_MAP[-1];
    },

    /**
     * 秒数格式化为 HH:MM:SS
     */
    formatDuration(seconds) {
        seconds = Math.max(0, Math.floor(seconds));
        const h = Math.floor(seconds / 3600);
        const m = Math.floor((seconds % 3600) / 60);
        const s = seconds % 60;
        return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    },

    /**
     * 获取当前时间戳字符串
     */
    now() {
        const d = new Date();
        const pad = n => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    },

    /**
     * DOM 元素获取
     */
    $(selector) { return document.querySelector(selector); },
    $$(selector) { return document.querySelectorAll(selector); },

    /**
     * 转义 HTML
     */
    escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    },

    /**
     * Toast 提示
     */
    showToast(message, type = 'info', duration = 3000) {
        const container = Utils.$('#toastContainer');
        const toast = document.createElement('div');
        toast.className = `toast ${type}`;
        toast.textContent = message;
        container.appendChild(toast);
        setTimeout(() => {
            toast.style.opacity = '0';
            toast.style.transition = 'opacity 0.3s';
            setTimeout(() => toast.remove(), 300);
        }, duration);
    },

    /**
     * 确认对话框（替代原生 confirm）
     * 返回 Promise<boolean>
     */
    showConfirm(message) {
        return new Promise((resolve) => {
            const dialog = Utils.$('#confirmDialog');
            const msgEl = Utils.$('#confirmMessage');
            const okBtn = Utils.$('#confirmOk');
            const cancelBtn = Utils.$('#confirmCancel');

            msgEl.textContent = message;
            dialog.style.display = 'flex';

            const cleanup = () => {
                dialog.style.display = 'none';
                okBtn.removeEventListener('click', onOk);
                cancelBtn.removeEventListener('click', onCancel);
            };
            const onOk = () => { cleanup(); resolve(true); };
            const onCancel = () => { cleanup(); resolve(false); };

            okBtn.addEventListener('click', onOk);
            cancelBtn.addEventListener('click', onCancel);
        });
    },

    /**
     * localStorage 草稿管理（文本纠正界面）
     */
    saveDraft(folderId, content) {
        localStorage.setItem(`draft_${folderId}`, content);
    },
    loadDraft(folderId) {
        return localStorage.getItem(`draft_${folderId}`);
    },
    clearDraft(folderId) {
        localStorage.removeItem(`draft_${folderId}`);
    },
};
