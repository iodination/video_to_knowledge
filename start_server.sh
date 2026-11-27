#!/bin/bash
# ====================================================================
# 抖音音频蒸馏助手 - Linux/macOS 启动脚本（基于 conda 环境 audio2text）
# ====================================================================
# 依赖：conda / Python 3.8+ / scrcpy / ffmpeg / Ollama
# ====================================================================

CONDA_ENV="audio2text"
cd "$(dirname "$0")" || exit 1

echo "================================================================"
echo " 抖音音频蒸馏助手 启动中..."
echo "================================================================"

# 初始化 conda（兼容 bash/zsh）
if [ -f "$HOME/miniconda3/etc/profile.d/conda.sh" ]; then
    source "$HOME/miniconda3/etc/profile.d/conda.sh"
elif [ -f "$HOME/anaconda3/etc/profile.d/conda.sh" ]; then
    source "$HOME/anaconda3/etc/profile.d/conda.sh"
elif [ -f "/opt/miniconda3/etc/profile.d/conda.sh" ]; then
    source "/opt/miniconda3/etc/profile.d/conda.sh"
elif [ -f "/opt/anaconda3/etc/profile.d/conda.sh" ]; then
    source "/opt/anaconda3/etc/profile.d/conda.sh"
fi

# 检查 conda 是否可用
if ! command -v conda >/dev/null 2>&1; then
    echo "[错误] 未检测到 conda，请先安装 Anaconda/Miniconda 并初始化"
    exit 1
fi

# 检查环境是否存在，不存在则创建
if ! conda env list | grep -q "^${CONDA_ENV} "; then
    echo "[提示] 未找到 conda 环境 ${CONDA_ENV}，正在创建..."
    conda create -n "$CONDA_ENV" python=3.10 -y || {
        echo "[错误] 创建 conda 环境失败"
        exit 1
    }
fi

# 激活环境
conda activate "$CONDA_ENV" || {
    echo "[错误] 激活 conda 环境 ${CONDA_ENV} 失败"
    exit 1
}

echo "[信息] 当前环境: ${CONDA_ENV} (${CONDA_PREFIX})"

# 检查依赖是否已安装，未安装则自动安装
if ! python -c "import flask" >/dev/null 2>&1; then
    echo "[提示] 正在安装 Python 依赖..."
    python -m pip install -r requirements.txt || {
        echo "[错误] 依赖安装失败，请手动执行: pip install -r requirements.txt"
        exit 1
    }
fi

echo "[信息] 启动 Flask 服务..."
echo "[信息] 浏览器将自动打开 http://127.0.0.1:5000"
echo "[信息] 按 Ctrl+C 可停止服务"
echo "================================================================"

python app.py
