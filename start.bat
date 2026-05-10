@echo off
chcp 65001 > nul
cd /d %~dp0

echo =====================================
echo  みんなの日本語 学習アプリ 起動
echo =====================================
echo.

python --version > nul 2>&1
if errorlevel 1 (
    echo [エラー] Python がインストールされていません。
    pause
    exit /b 1
)

REM OpenAI API キー（音声機能を使う場合のみ）
REM set OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxx

echo [1/2] ライブラリをインストール中...
python -m pip install --quiet -r requirements.txt
if errorlevel 1 (
    echo [エラー] ライブラリのインストールに失敗しました。
    pause
    exit /b 1
)
echo.

echo [2/2] アプリを起動します。
echo ブラウザで http://127.0.0.1:5001 を開いてください。
echo 管理者ログイン: admin / admin123
echo 停止するには Ctrl+C を押してください。
echo.
python app.py

pause
