/**
 * API 通信封装
 * - 统一请求函数（含网络错误重试）
 * - 所有 Fetch 请求函数
 */

const Api = {
    /**
     * 统一请求函数
     * - 网络错误自动重试（最多 3 次，间隔 1 秒）
     * - 业务错误抛出异常
     */
    async request(url, options = {}, retries = 3) {
        for (let attempt = 0; attempt < retries; attempt++) {
            try {
                const resp = await fetch(url, {
                    headers: { 'Content-Type': 'application/json' },
                    ...options,
                });
                const data = await resp.json();
                if (!resp.ok) {
                    const errMsg = (data.error) || `请求失败: ${resp.status}`;
                    if (Log) Log.error(`API错误: ${errMsg}`);
                    throw new Error(errMsg);
                }
                return data;
            } catch (err) {
                if (attempt < retries - 1 && err instanceof TypeError) {
                    // 网络错误，重试
                    if (Log) Log.warning(`网络错误，重试中 (${attempt + 1}/${retries})...`);
                    await new Promise(r => setTimeout(r, 1000));
                    continue;
                }
                throw err;
            }
        }
    },

    // ===== 系统 =====
    getStatus()             { return this.request('/api/status'); },
    selectRoot()            { return this.request('/api/root/select', { method: 'POST', body: '{}' }); },
    getSelectResult()       { return this.request('/api/root/select/result'); },
    setRoot(path)           { return this.request('/api/root/set', { method: 'POST', body: JSON.stringify({ root_path: path }) }); },
    refreshCache()          { return this.request('/api/root/refresh'); },
    health()                { return this.request('/api/health'); },
    getLogs()               { return this.request('/api/logs'); },
    clearLogs()             { return this.request('/api/logs/clear', { method: 'POST' }); },
    pullOllama(model)       { return this.request('/api/ollama/pull', { method: 'POST', body: JSON.stringify({ model }) }); },

    // ===== 录制 =====
    recordingStart()                { return this.request('/api/recording/start', { method: 'POST', body: '{}' }); },
    recordingStop()                 { return this.request('/api/recording/stop', { method: 'POST' }); },
    recordingStatus()               { return this.request('/api/recording/status'); },
    recordingClips()                { return this.request('/api/recording/clips'); },
    recordingDeleteClip(folderId)   { return this.request('/api/recording/clips/delete', { method: 'POST', body: JSON.stringify({ folder_id: folderId }) }); },
    recordingMergeClips(folderIds)  { return this.request('/api/recording/clips/merge', { method: 'POST', body: JSON.stringify({ folder_ids: folderIds }) }); },
    recordingTranscriptionProgress(){ return this.request('/api/recording/transcription/progress'); },
    recordingTranscriptionRetry(fid){ return this.request('/api/recording/transcription/retry', { method: 'POST', body: JSON.stringify({ folder_id: fid }) }); },
    recordingNextNumber()           { return this.request('/api/recording/next-number'); },

    // ===== 纠正 =====
    correctionList()         { return this.request('/api/correction/list'); },
    correctionLoad(folderId) { return this.request(`/api/correction/load/${folderId}`); },
    correctionSave(folderId, content) {
        return this.request('/api/correction/save', {
            method: 'POST',
            body: JSON.stringify({ folder_id: folderId, content }),
        });
    },
    correctionAudioUrl(folderId) { return `/api/correction/audio/${folderId}`; },

    // ===== 蒸馏 =====
    distillationList()              { return this.request('/api/distillation/list'); },
    distillationSetOutputDir(dir)   { return this.request('/api/distillation/output_dir/set', { method: 'POST', body: JSON.stringify({ output_dir: dir }) }); },
    distillationStart(folderIds)    { return this.request('/api/distillation/start', { method: 'POST', body: JSON.stringify({ folder_ids: folderIds }) }); },
    distillationContinue()          { return this.request('/api/distillation/continue', { method: 'POST' }); },
    distillationStop()              { return this.request('/api/distillation/stop', { method: 'POST' }); },
    distillationProgress()          { return this.request('/api/distillation/progress'); },
    distillationResult(folderId)    { return this.request(`/api/distillation/result/${folderId}`); },
    distillationRetry(folderId)     { return this.request('/api/distillation/retry', { method: 'POST', body: JSON.stringify({ folder_id: folderId }) }); },
    distillationPrompt()            { return this.request('/api/distillation/prompt'); },
};
