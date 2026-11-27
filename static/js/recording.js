/**
 * 录制分割界面逻辑
 * - 起始编号显示
 * - 录制控制（开始/停止）
 * - 片段列表（删除/合并）
 * - 转录进度
 */
const Recording = {
    _isRecording: false,
    _recordTimer: null,
    _recordStartTs: 0,
    _clips: [],
    _selectedClips: new Set(),

    /**
     * 初始化
     */
    init() {
        // 绑定按钮
        Utils.$('#btnStartRecord').addEventListener('click', () => this.startRecording());
        Utils.$('#btnStopRecord').addEventListener('click', () => this.stopRecording());
        Utils.$('#btnMergeClips').addEventListener('click', () => this.mergeClips());
        Utils.$('#displayRows').addEventListener('change', () => this.renderClips());

        // 启动轮询
        Polling.start('recording-status');
        Polling.start('transcription-progress');
    },

    /**
     * 进入该 Tab 时调用
     */
    onTabEnter() {
        this.refreshStatus();
        this.refreshClips();
        this.refreshTranscription();
    },

    /**
     * 离开该 Tab 时调用
     */
    onTabLeave() {},

    /**
     * 刷新起始编号显示
     */
    async refreshStartNumber() {
        try {
            const data = await Api.recordingNextNumber();
            if (data.success) {
                Utils.$('#startNumber').textContent = data.next_number;
                // 推算最大编号
                const maxNum = parseInt(data.next_number) - 1;
                Utils.$('#maxNumber').textContent = maxNum > 0 ? String(maxNum).padStart(6, '0') : '无';
            }
        } catch (e) {}
    },

    /**
     * 刷新录制状态（轮询）
     */
    async refreshStatus() {
        try {
            const data = await Api.recordingStatus();
            if (!data.success) return;

            this._isRecording = data.is_recording;
            const statusEl = Utils.$('#recordStatus');
            const startBtn = Utils.$('#btnStartRecord');
            const stopBtn = Utils.$('#btnStopRecord');

            if (data.is_recording) {
                statusEl.textContent = '● 录制中';
                statusEl.className = 'status-indicator recording';
                startBtn.disabled = true;
                stopBtn.disabled = false;
                // 启动计时器
                if (!this._recordTimer) {
                    this._recordStartTs = Date.now() - (data.duration * 1000);
                    this._recordTimer = setInterval(() => {
                        const elapsed = Math.floor((Date.now() - this._recordStartTs) / 1000);
                        Utils.$('#recordDuration').textContent = Utils.formatDuration(elapsed);
                    }, 1000);
                }
            } else if (data.is_post_processing) {
                statusEl.textContent = '● 分割中';
                statusEl.className = 'status-indicator processing';
                startBtn.disabled = true;
                stopBtn.disabled = true;
                this._stopTimer();
            } else {
                statusEl.textContent = '● 空闲';
                statusEl.className = 'status-indicator idle';
                startBtn.disabled = false;
                stopBtn.disabled = true;
                this._stopTimer();
            }
        } catch (e) {}
    },

    _stopTimer() {
        if (this._recordTimer) {
            clearInterval(this._recordTimer);
            this._recordTimer = null;
        }
    },

    /**
     * 开始录制
     */
    async startRecording() {
        if (!App.rootPath) {
            Utils.showToast('请先选择根目录', 'warning');
            return;
        }
        // 健康检查
        const health = App.healthStatus;
        if (health && !health.scrcpy.available) {
            Utils.showToast('scrcpy 未安装或不在 PATH', 'error');
            return;
        }
        if (health && !health.ffmpeg.available) {
            Utils.showToast('ffmpeg 未安装或不在 PATH', 'error');
            return;
        }
        if (health && !health.adb_device.connected) {
            Utils.showToast('请连接 Android 设备并开启 USB 调试', 'warning');
            return;
        }

        try {
            const data = await Api.recordingStart();
            if (data.success) {
                Log.success('录制已开始');
                Utils.showToast('录制已开始', 'success');
                this._recordStartTs = Date.now();
                this.refreshStatus();
            } else {
                Utils.showToast(data.error || '录制启动失败', 'error');
            }
        } catch (e) {
            Utils.showToast('录制启动失败: ' + e.message, 'error');
        }
    },

    /**
     * 停止录制
     */
    async stopRecording() {
        if (!await Utils.showConfirm('确认停止录制？停止后将自动分割并启动转录。')) return;
        try {
            const data = await Api.recordingStop();
            if (data.success) {
                Log.success('录制已停止，正在后处理');
                Utils.showToast('录制已停止，正在分割音频...', 'success');
                this._stopTimer();
                this.refreshStatus();
            } else {
                Utils.showToast(data.error || '停止失败', 'error');
            }
        } catch (e) {
            Utils.showToast('停止失败: ' + e.message, 'error');
        }
    },

    /**
     * 刷新片段列表
     */
    async refreshClips() {
        try {
            const data = await Api.recordingClips();
            if (data.success) {
                this._clips = data.clips || [];
                this.renderClips();
                this.refreshStartNumber();
            }
        } catch (e) {}
    },

    /**
     * 渲染片段列表
     */
    renderClips() {
        const tbody = Utils.$('#clipsTbody');
        const displayRows = parseInt(Utils.$('#displayRows').value) || 20;

        // 按编号降序，取最新 displayRows 行
        const sorted = [...this._clips].sort((a, b) => b.id.localeCompare(a.id));
        const shown = sorted.slice(0, displayRows);

        if (shown.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" class="empty-tip">暂无片段，请开始录制</td></tr>';
            Utils.$('#clipsStats').textContent = '共 0 个片段 | 总时长 00:00:00';
            return;
        }

        // 统计总时长
        let totalMs = 0;
        this._clips.forEach(c => totalMs += (c.duration_ms || 0));

        tbody.innerHTML = shown.map(c => {
            const stateInfo = Utils.getStateInfo(c.state);
            let rowClass = '';
            if (c.state === 1) rowClass = 'row-recording';
            else if (c.state === 8) rowClass = 'row-failed';

            // 操作按钮
            let actions = '';
            const canDelete = [0, 2, 3].includes(c.state);
            // 重试转录：state=8（失败，原因为转录）或 state=0 且已存在音频（服务重启后回退的片段）
            const canRetry = (c.state === 8 && c.failure_reason === 'transcribe')
                          || (c.state === 0 && c.has_audio);
            if (canDelete) {
                actions += `<button class="btn btn-sm btn-danger" onclick="Recording.deleteClip('${c.id}')">删除</button>`;
            } else {
                actions += `<button class="btn btn-sm" disabled>锁定</button>`;
            }
            if (canRetry) {
                const retryLabel = (c.state === 0) ? '重新转录' : '重试转录';
                actions += ` <button class="btn btn-sm btn-warning" onclick="Recording.retryTranscription('${c.id}')">${retryLabel}</button>`;
            }

            // 复选框（仅相邻可选，由合并按钮校验）
            const canSelect = [0, 2, 3].includes(c.state);
            const checkbox = canSelect
                ? `<input type="checkbox" data-id="${c.id}" ${this._selectedClips.has(c.id) ? 'checked' : ''} onchange="Recording.toggleSelect('${c.id}', this.checked)">`
                : '<input type="checkbox" disabled>';

            return `
                <tr class="${rowClass}">
                    <td>${checkbox}</td>
                    <td>${c.id}</td>
                    <td>${c.duration}</td>
                    <td>${stateInfo.icon} ${stateInfo.text}</td>
                    <td>${actions}</td>
                </tr>
            `;
        }).join('');

        Utils.$('#clipsStats').textContent = `共 ${this._clips.length} 个片段 | 总时长 ${Utils.formatDuration(Math.floor(totalMs / 1000))}`;
    },

    toggleSelect(id, checked) {
        if (checked) this._selectedClips.add(id);
        else this._selectedClips.delete(id);
    },

    /**
     * 删除片段
     */
    async deleteClip(folderId) {
        if (!await Utils.showConfirm(`确认删除片段 ${folderId}？删除后编号将重排。`)) return;
        try {
            const data = await Api.recordingDeleteClip(folderId);
            if (data.success) {
                Log.success(`已删除片段 ${folderId}`);
                Utils.showToast('删除成功', 'success');
                this._selectedClips.delete(folderId);
                this.refreshClips();
            } else {
                Utils.showToast(data.error || '删除失败', 'error');
            }
        } catch (e) {
            Utils.showToast('删除失败: ' + e.message, 'error');
        }
    },

    /**
     * 合并选中片段
     */
    async mergeClips() {
        if (this._selectedClips.size < 2) {
            Utils.showToast('请至少选择两个片段', 'warning');
            return;
        }
        const ids = Array.from(this._selectedClips).sort();
        // 校验相邻
        for (let i = 0; i < ids.length - 1; i++) {
            if (parseInt(ids[i + 1]) - parseInt(ids[i]) !== 1) {
                Utils.showToast('仅允许合并相邻编号的片段', 'error');
                return;
            }
        }
        if (!await Utils.showConfirm(`确认合并片段 ${ids.join(', ')}？合并后取最小编号 ${ids[0]}`)) return;

        try {
            const data = await Api.recordingMergeClips(ids);
            if (data.success) {
                Log.success(`已合并片段 ${ids.join('+')} → ${data.new_id}`);
                Utils.showToast('合并成功', 'success');
                this._selectedClips.clear();
                this.refreshClips();
            } else {
                Utils.showToast(data.error || '合并失败', 'error');
            }
        } catch (e) {
            Utils.showToast('合并失败: ' + e.message, 'error');
        }
    },

    /**
     * 重试转录
     */
    async retryTranscription(folderId) {
        try {
            const data = await Api.recordingTranscriptionRetry(folderId);
            if (data.success) {
                Log.info(`重试转录 ${folderId}`);
                Utils.showToast('已请求重试转录', 'info');
                this.refreshClips();
            } else {
                Utils.showToast(data.error || '重试失败', 'error');
            }
        } catch (e) {
            Utils.showToast('重试失败: ' + e.message, 'error');
        }
    },

    /**
     * 刷新转录进度（轮询）
     */
    async refreshTranscription() {
        try {
            const data = await Api.recordingTranscriptionProgress();
            if (!data.success) return;

            const card = Utils.$('#transcriptionCard');
            if (data.running || (data.processed > 0 && !data.done)) {
                card.style.display = 'block';
                const current = data.current || '-';
                Utils.$('#transcriptionText').textContent =
                    data.running ? `正在转录 ${current} (${data.processed}/${data.total})` : '转录已完成';
                Utils.$('#transcriptionFill').style.width = data.percentage + '%';
                Utils.$('#transcriptionInfo').textContent = `进度: ${data.percentage}% | 失败: ${data.failed.length}`;
            } else if (data.done) {
                card.style.display = 'block';
                Utils.$('#transcriptionText').textContent = '转录全部完成';
                Utils.$('#transcriptionFill').style.width = '100%';
                Utils.$('#transcriptionInfo').textContent = `成功 ${data.processed - data.failed.length}，失败 ${data.failed.length}`;
            } else {
                card.style.display = 'none';
            }

            // 转录进行中或刚完成时刷新片段列表
            if (data.running || data.done) {
                this.refreshClips();
            }
        } catch (e) {}
    },
};
