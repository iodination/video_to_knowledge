/**
 * 文本纠正界面逻辑
 * - 片段列表（state >= 2）
 * - 文本加载/编辑/保存
 * - 草稿自动保存（localStorage，每 5 秒 + 失焦）
 * - 丢弃确认保护
 * - 音频播放器（保持原生 HTML5 播放器不变）
 */
const Correction = {
    _items: [],
    _currentId: null,
    _editorDirty: false,
    _draftTimer: null,
    _filterPendingOnly: false,

    init() {
        // 绑定事件
        Utils.$('#btnPrevCorrection').addEventListener('click', () => this.gotoPrev());
        Utils.$('#btnNextCorrection').addEventListener('click', () => this.gotoNext());
        Utils.$('#btnConfirmCorrection').addEventListener('click', () => this.save());
        Utils.$('#btnLoadAudio').addEventListener('click', () => this.loadAudio());
        Utils.$('#correctionFilterPending').addEventListener('change', (e) => {
            this._filterPendingOnly = e.target.checked;
            this.renderList();
        });

        // 编辑器内容变更监听
        const editor = Utils.$('#correctionEditor');
        editor.addEventListener('input', () => {
            this._editorDirty = true;
            Utils.$('#editorStatus').textContent = '未保存 ⚠️';
            Utils.$('#editorStatus').className = 'editor-status';
        });
        editor.addEventListener('blur', () => {
            if (this._currentId) {
                Utils.saveDraft(this._currentId, editor.value);
            }
        });

        // 草稿自动保存：每 5 秒
        this._draftTimer = setInterval(() => {
            if (this._currentId && this._editorDirty) {
                Utils.saveDraft(this._currentId, editor.value);
            }
        }, 5000);

        // beforeunload 事件
        window.addEventListener('beforeunload', (e) => {
            if (this._editorDirty) {
                e.preventDefault();
                e.returnValue = '';
            }
        });
    },

    onTabEnter() {
        this.refreshList();
    },

    async onTabLeave() {
        // 切换 Tab 时若有未保存内容，提示丢弃
        if (this._editorDirty) {
            const ok = await Utils.showConfirm('当前修改尚未保存，是否丢弃？');
            if (!ok) return false;
            this._editorDirty = false;
            if (this._currentId) Utils.clearDraft(this._currentId);
        }
        return true;
    },

    /**
     * 刷新片段列表
     */
    async refreshList() {
        try {
            const data = await Api.correctionList();
            if (data.success) {
                this._items = data.items || [];
                Utils.$('#correctionTotal').textContent = data.total;
                Utils.$('#correctionPending').textContent = data.pending;
                Utils.$('#correctionRootPath').textContent = App.rootPath || '未设置';
                this.renderList();
            }
        } catch (e) {}
    },

    renderList() {
        const container = Utils.$('#correctionListContainer');
        let items = this._items;
        if (this._filterPendingOnly) {
            items = items.filter(it => it.state === 2);
        }

        if (items.length === 0) {
            container.innerHTML = '<div class="empty-tip">暂无片段</div>';
            return;
        }

        container.innerHTML = items.map(it => {
            const stateInfo = Utils.getStateInfo(it.state);
            const active = it.id === this._currentId ? 'active' : '';
            return `
                <div class="list-item ${active}" onclick="Correction.selectClip('${it.id}')">
                    <span class="item-icon">${stateInfo.icon}</span>
                    <span class="item-id">${it.id}</span>
                    <span class="item-state">${stateInfo.text}</span>
                </div>
            `;
        }).join('');
    },

    /**
     * 选择片段
     */
    async selectClip(folderId, force = false) {
        // 未保存提示
        if (!force && this._editorDirty) {
            const ok = await Utils.showConfirm('当前修改尚未保存，是否丢弃？');
            if (!ok) return;
            this._editorDirty = false;
            if (this._currentId) Utils.clearDraft(this._currentId);
        }

        this._currentId = folderId;
        this.renderList();

        try {
            const data = await Api.correctionLoad(folderId);
            const editor = Utils.$('#correctionEditor');
            const label = Utils.$('#editorLabel');
            const statusEl = Utils.$('#editorStatus');
            const confirmBtn = Utils.$('#btnConfirmCorrection');
            const titleEl = Utils.$('#correctionEditorTitle');

            titleEl.textContent = `当前: ${folderId}`;

            if (!data.success) {
                editor.value = '';
                editor.disabled = true;
                label.textContent = data.error || '加载失败';
                confirmBtn.disabled = true;
                statusEl.textContent = '';
                return;
            }

            // 检查是否有草稿
            const draft = Utils.loadDraft(folderId);
            if (draft && draft !== data.content) {
                const restore = await Utils.showConfirm('检测到未保存的草稿，是否恢复？');
                if (restore) {
                    editor.value = draft;
                    this._editorDirty = true;
                    statusEl.textContent = '未保存 ⚠️（已恢复草稿）';
                } else {
                    editor.value = data.content;
                    Utils.clearDraft(folderId);
                    this._editorDirty = false;
                    statusEl.textContent = '已保存 ✅';
                    statusEl.className = 'editor-status saved';
                }
            } else {
                editor.value = data.content;
                this._editorDirty = false;
                statusEl.textContent = '已保存 ✅';
                statusEl.className = 'editor-status saved';
            }

            label.textContent = data.label || '';
            // 只读模式
            if (data.mode === 'readonly') {
                editor.disabled = true;
                confirmBtn.disabled = true;
            } else {
                editor.disabled = false;
                confirmBtn.disabled = false;
            }

            // 切换片段时卸载音频（避免混淆）
            Utils.$('#audioPlayer').src = '';
        } catch (e) {
            Utils.showToast('加载失败: ' + e.message, 'error');
        }
    },

    /**
     * 上一个
     */
    async gotoPrev() {
        if (this._editorDirty) {
            const ok = await Utils.showConfirm('当前修改尚未保存，是否丢弃？');
            if (!ok) return;
            this._editorDirty = false;
            if (this._currentId) Utils.clearDraft(this._currentId);
        }
        const ids = this._items.map(it => it.id).sort();
        const idx = ids.indexOf(this._currentId);
        if (idx > 0) {
            this.selectClip(ids[idx - 1], true);
        } else {
            Utils.showToast('已是第一个片段', 'info');
        }
    },

    /**
     * 下一个
     */
    async gotoNext() {
        if (this._editorDirty) {
            const ok = await Utils.showConfirm('当前修改尚未保存，是否丢弃？');
            if (!ok) return;
            this._editorDirty = false;
            if (this._currentId) Utils.clearDraft(this._currentId);
        }
        const ids = this._items.map(it => it.id).sort();
        const idx = ids.indexOf(this._currentId);
        if (idx >= 0 && idx < ids.length - 1) {
            this.selectClip(ids[idx + 1], true);
        } else {
            Utils.showToast('已是最后一个片段', 'info');
        }
    },

    /**
     * 保存纠正文本
     */
    async save() {
        if (!this._currentId) return;
        const editor = Utils.$('#correctionEditor');
        const content = editor.value;

        try {
            const data = await Api.correctionSave(this._currentId, content);
            if (data.success) {
                Log.success(`已生成/更新 corrected.txt (编号: ${this._currentId})`);
                Utils.showToast('保存成功', 'success');
                Utils.clearDraft(this._currentId);
                this._editorDirty = false;
                const statusEl = Utils.$('#editorStatus');
                statusEl.textContent = '已保存 ✅';
                statusEl.className = 'editor-status saved';

                // 刷新列表
                await this.refreshList();

                // 自动跳转下一个待纠正片段
                if (data.all_done) {
                    Log.success(`✅ 所有片段已纠正完成！总计: ${this._items.length} 个`);
                    Utils.showToast('所有片段已纠正完成！', 'success');
                    editor.value = '';
                    editor.disabled = true;
                    editor.placeholder = '🎉 所有片段已纠正完成！请切换到「蒸馏提取」界面继续处理。';
                    Utils.$('#btnConfirmCorrection').disabled = true;
                } else if (data.next_id) {
                    this.selectClip(data.next_id, true);
                }
            } else {
                Utils.showToast(data.error || '保存失败', 'error');
            }
        } catch (e) {
            Utils.showToast('保存失败: ' + e.message, 'error');
        }
    },

    /**
     * 加载音频（保持原生 HTML5 播放器）
     */
    loadAudio() {
        if (!this._currentId) {
            Utils.showToast('请先选择片段', 'warning');
            return;
        }
        const player = Utils.$('#audioPlayer');
        player.src = Api.correctionAudioUrl(this._currentId);
        player.load();
        Utils.showToast('音频已加载', 'info');
    },
};
