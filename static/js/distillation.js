/**
 * 蒸馏提取界面逻辑
 * - 片段列表（state >= 2，仅 state=3 可勾选）
 * - 提示词只读展示
 * - 存放目录选择
 * - 开始/继续/停止蒸馏
 * - 蒸馏进度轮询
 * - 蒸馏结果展示
 */
const Distillation = {
    _items: [],
    _selectedIds: new Set(),
    _currentViewId: null,
    _filterPendingOnly: false,

    init() {
        Utils.$('#btnSelectAll').addEventListener('click', () => this.selectAll());
        Utils.$('#btnInvertSelect').addEventListener('click', () => this.invertSelect());
        Utils.$('#btnSelectPending').addEventListener('click', () => this.selectPending());
        Utils.$('#btnStartDistill').addEventListener('click', () => this.start());
        Utils.$('#btnContinueDistill').addEventListener('click', () => this.continueDistill());
        Utils.$('#btnStopDistill').addEventListener('click', () => this.stop());
        Utils.$('#btnBrowseOutput').addEventListener('click', () => this.browseOutput());
        Utils.$('#distillFilterPending').addEventListener('change', (e) => {
            this._filterPendingOnly = e.target.checked;
            this.renderList();
        });

        // 加载提示词模板
        this.loadPrompt();

        // 启动轮询
        Polling.start('distillation-progress');
    },

    onTabEnter() {
        this.refreshList();
    },

    onTabLeave() {},

    /**
     * 加载提示词模板
     */
    async loadPrompt() {
        try {
            const data = await Api.distillationPrompt();
            if (data.success) {
                Utils.$('#distillPrompt').value = data.prompt;
            }
        } catch (e) {}
    },

    /**
     * 刷新片段列表
     */
    async refreshList() {
        try {
            const data = await Api.distillationList();
            if (data.success) {
                this._items = data.items || [];
                Utils.$('#distillTotal').textContent = data.total;
                Utils.$('#distillCorrected').textContent = data.corrected;
                Utils.$('#distillRootPath').textContent = App.rootPath || '未设置';
                Utils.$('#distillScriptStatus').textContent =
                    data.distiller_loaded ? '✅ 已加载 scripts/distiller.py' : '❌ 未找到蒸馏脚本';
                if (data.output_dir) {
                    Utils.$('#distillOutputDir').value = data.output_dir;
                }
                this.renderList();
            }
        } catch (e) {}
    },

    renderList() {
        const container = Utils.$('#distillListContainer');
        let items = this._items;
        if (this._filterPendingOnly) {
            items = items.filter(it => it.state === 3);
        }

        if (items.length === 0) {
            container.innerHTML = '<div class="empty-tip">暂无片段</div>';
            return;
        }

        container.innerHTML = items.map(it => {
            const stateInfo = Utils.getStateInfo(it.state);
            const active = it.id === this._currentViewId ? 'active' : '';
            const canSelect = it.selectable;
            const checked = this._selectedIds.has(it.id) ? 'checked' : '';
            const checkbox = canSelect
                ? `<input type="checkbox" data-id="${it.id}" ${checked} onchange="Distillation.toggleSelect('${it.id}', this.checked)">`
                : '<input type="checkbox" disabled>';

            // 失败且可重试的片段显示重试按钮
            let retryBtn = '';
            if (it.state === 8 && it.failure_reason === 'distill') {
                retryBtn = ` <button class="btn btn-sm btn-warning" onclick="Distillation.retryOne('${it.id}')">重试</button>`;
            }

            return `
                <div class="list-item ${active}" onclick="Distillation.viewResult('${it.id}')">
                    ${checkbox}
                    <span class="item-icon">${stateInfo.icon}</span>
                    <span class="item-id">${it.id}</span>
                    <span class="item-state">${it.label || stateInfo.text}</span>
                    ${retryBtn}
                </div>
            `;
        }).join('');
    },

    toggleSelect(id, checked) {
        if (checked) this._selectedIds.add(id);
        else this._selectedIds.delete(id);
    },

    selectAll() {
        this._items.forEach(it => {
            if (it.selectable) this._selectedIds.add(it.id);
        });
        this.renderList();
    },

    invertSelect() {
        this._items.forEach(it => {
            if (it.selectable) {
                if (this._selectedIds.has(it.id)) this._selectedIds.delete(it.id);
                else this._selectedIds.add(it.id);
            }
        });
        this.renderList();
    },

    selectPending() {
        this._selectedIds.clear();
        this._items.forEach(it => {
            if (it.state === 3) this._selectedIds.add(it.id);
        });
        this.renderList();
    },

    /**
     * 查看蒸馏结果
     */
    async viewResult(folderId) {
        this._currentViewId = folderId;
        this.renderList();
        try {
            const data = await Api.distillationResult(folderId);
            if (data.success) {
                const resultEl = Utils.$('#distillResult');
                if (data.exists) {
                    resultEl.value = data.content;
                    Utils.$('#distillResultLabel').textContent = `蒸馏结果 (编号: ${folderId}):`;
                } else {
                    resultEl.value = '';
                    resultEl.placeholder = '该片段尚未蒸馏，请点击【开始蒸馏】处理';
                    Utils.$('#distillResultLabel').textContent = `蒸馏结果 (编号: ${folderId}):`;
                }
            }
        } catch (e) {}
    },

    /**
     * 浏览存放目录
     */
    async browseOutput() {
        // 复用根目录选择对话框机制
        try {
            await Api.selectRoot();
            Utils.showToast('请在弹出的对话框中选择存放目录', 'info');
            // 轮询获取结果
            const pollResult = async () => {
                for (let i = 0; i < 60; i++) {
                    await new Promise(r => setTimeout(r, 1000));
                    const data = await Api.getSelectResult();
                    if (data.status === 'done' && data.root_path) {
                        // 中文路径检测：distiller.py 写文件时对中文路径支持不佳
                        if (App._containsNonAscii(data.root_path)) {
                            Log.warning(`所选存放目录包含非英文字符: ${data.root_path}`);
                            const confirmed = await Utils.showConfirm(
                                '⚠️ 检测到存放目录路径包含中文或非英文字符，可能导致蒸馏结果写入失败。\n\n' +
                                '建议选择纯英文路径。\n\n是否仍要继续？'
                            );
                            if (!confirmed) {
                                Utils.showToast('已取消设置，请重新选择纯英文目录', 'info');
                                return;
                            }
                        }
                        const setRes = await Api.distillationSetOutputDir(data.root_path);
                        if (setRes.success) {
                            Utils.$('#distillOutputDir').value = setRes.output_dir;
                            Utils.showToast('存放目录已设置', 'success');
                        }
                        return;
                    }
                    if (data.status === 'cancelled') {
                        Utils.showToast('已取消选择', 'info');
                        return;
                    }
                }
            };
            pollResult();
        } catch (e) {
            Utils.showToast('选择目录失败: ' + e.message, 'error');
        }
    },

    /**
     * 开始蒸馏
     */
    async start() {
        const ids = Array.from(this._selectedIds);
        if (ids.length === 0) {
            Utils.showToast('请至少选择一个待蒸馏片段', 'warning');
            return;
        }
        if (!await Utils.showConfirm(`确认对选中的 ${ids.length} 个片段开始蒸馏？`)) return;

        try {
            const data = await Api.distillationStart(ids);
            if (data.success) {
                Log.success(`蒸馏任务已启动，共 ${data.total} 个片段`);
                Utils.showToast('蒸馏已开始', 'success');
                Utils.$('#btnStartDistill').disabled = true;
                Utils.$('#distillProgressArea').style.display = 'block';
            } else {
                Utils.showToast(data.error || '启动失败', 'error');
            }
        } catch (e) {
            Utils.showToast('启动失败: ' + e.message, 'error');
        }
    },

    /**
     * 继续蒸馏
     */
    async continueDistill() {
        try {
            const data = await Api.distillationContinue();
            if (data.success) {
                Log.info('蒸馏流程已继续');
                Utils.showToast('已继续蒸馏', 'success');
                Utils.$('#btnContinueDistill').style.display = 'none';
            }
        } catch (e) {}
    },

    /**
     * 停止蒸馏
     */
    async stop() {
        if (!await Utils.showConfirm('确认停止蒸馏？将等待当前片段完成。')) return;
        try {
            const data = await Api.distillationStop();
            if (data.success) {
                Utils.showToast('已请求停止', 'info');
            }
        } catch (e) {}
    },

    /**
     * 重试单个失败片段
     */
    async retryOne(folderId) {
        try {
            const data = await Api.distillationRetry(folderId);
            if (data.success) {
                Log.info(`重试蒸馏 ${folderId}`);
                Utils.showToast('已请求重试', 'info');
                this.refreshList();
            } else {
                Utils.showToast(data.error || '重试失败', 'error');
            }
        } catch (e) {
            Utils.showToast('重试失败: ' + e.message, 'error');
        }
    },

    /**
     * 刷新蒸馏进度（轮询）
     */
    async refreshProgress() {
        try {
            const data = await Api.distillationProgress();
            if (!data.success) return;

            const area = Utils.$('#distillProgressArea');
            const startBtn = Utils.$('#btnStartDistill');
            const continueBtn = Utils.$('#btnContinueDistill');
            const stopBtn = Utils.$('#btnStopDistill');

            if (data.running || data.status === 'running') {
                area.style.display = 'block';
                startBtn.disabled = true;
                stopBtn.style.display = 'inline-block';
                continueBtn.style.display = 'none';
                const current = data.current || '-';
                Utils.$('#distillProgressText').textContent =
                    `正在蒸馏 ${current} (${data.processed}/${data.total})`;
                Utils.$('#distillProgressFill').style.width = data.percentage + '%';
                Utils.$('#distillStatusText').textContent = `状态: 运行中 | 进度: ${data.percentage}%`;
                this.refreshList();
            } else if (data.paused) {
                area.style.display = 'block';
                startBtn.disabled = false;
                continueBtn.style.display = 'inline-block';
                stopBtn.style.display = 'none';
                Utils.$('#distillProgressText').textContent = '蒸馏已暂停';
                Utils.$('#distillStatusText').textContent = '⚠️ 连续3次失败，请检查后点击【继续蒸馏】';
            } else if (data.done) {
                area.style.display = 'block';
                startBtn.disabled = false;
                stopBtn.style.display = 'none';
                continueBtn.style.display = 'none';
                Utils.$('#distillProgressText').textContent = '蒸馏全部完成';
                Utils.$('#distillProgressFill').style.width = '100%';
                const failCount = data.failed.length;
                Utils.$('#distillStatusText').textContent =
                    `状态: 已完成 | 成功 ${data.processed - failCount}，失败 ${failCount}`;
                this.refreshList();
            } else if (data.status === 'stopped') {
                area.style.display = 'block';
                startBtn.disabled = false;
                stopBtn.style.display = 'none';
                Utils.$('#distillProgressText').textContent = '蒸馏已停止';
                Utils.$('#distillStatusText').textContent = '状态: 已停止';
            } else {
                area.style.display = 'none';
                startBtn.disabled = false;
                stopBtn.style.display = 'none';
                continueBtn.style.display = 'none';
            }

            // 错误信息
            if (data.error) {
                Utils.$('#distillErrorArea').textContent = data.error;
            } else {
                Utils.$('#distillErrorArea').textContent = '';
            }
        } catch (e) {}
    },
};
