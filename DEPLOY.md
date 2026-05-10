# みんなの日本語 学習アプリ デプロイ手順

ベトナム人向け「みんなの日本語」音声を使った日本語学習アプリの公開手順です。
JLPT N3 アプリと同じ手順なので、慣れていれば 30 分ほどで公開URLが発行できます。

---

## 0. 事前準備（一度だけ）

すでに完了しているはずのもの：
- Python のインストール
- Git のインストール
- GitHub アカウント
- Render アカウント

これらが揃っていればステップ1から進められます。

---

## 1. ローカル動作確認

PowerShell を開いて：

```
cd C:\Users\User\Downloads\minna_app
python -m pip install -r requirements.txt
python app.py
```

ブラウザで http://127.0.0.1:5001 を開く（**ポート番号 5001 です**。JLPT N3 アプリと被らないように分けてあります）

`admin` / `admin123` でログインできれば成功。`Ctrl+C` で停止。

---

## 2. GitHub にコードを push

```
cd C:\Users\User\Downloads\minna_app
git init
git branch -M main
git add .
git commit -m "Initial commit: Minna no Nihongo learning app"
```

GitHub の https://github.com/new で新規リポジトリ作成：
- Repository name: `minna-app`
- Public/Private はお好みで
- README、.gitignore、license は **追加しない**

作成後、表示される URL を使って push：

```
git remote add origin https://github.com/tomomaeda-v/minna-app.git
git push -u origin main
```

---

## 3. Render Blueprint で一括デプロイ

1. https://dashboard.render.com/ にログイン
2. 右上 **「+ New」** → **「Blueprint」**
3. リポジトリ一覧から `minna-app` を選択（初回は GitHub App の設定で `minna-app` を許可リストに追加）
4. Blueprint Name: `minna` 等
5. **Apply**

5〜10分で：
- Web Service: `minna-app`
- PostgreSQL: `minna-db`

が自動構築され、`https://minna-app-xxxx.onrender.com` のような URL が発行されます。

---

## 4. OpenAI API キーを設定（音声機能を使うなら必須）

1. Render ダッシュボード → `minna-app` をクリック
2. 左メニュー **「Environment」**
3. `OPENAI_API_KEY` の **「Edit」** → OpenAI のキー（`sk-...`）を貼り付け → Save
4. 自動で再デプロイ

---

## 5. 教材の登録（音声→自動抽出）

1. 公開URLにアクセス → `admin` / `admin123` でログイン
2. **「音声アップロード（自動抽出）」** へ
3. 課を選択（第1課〜第50課）
4. Drive からダウンロードした音声ファイル（mp3 等）を選択
5. **「抽出開始」** → 1〜3分で文字起こし＆ベトナム語訳が完了
6. 単語・例文をレビューしてチェック → **「選択した項目をインポート」**
7. その課の編集画面が開き、登録された単語・例文を確認できます

学習者は右上の **「ログアウト」** でログアウト後、新規登録から学習を開始できます。

---

## 注意事項

- **無料プランは初回アクセス時に 30〜60秒の起動時間** あり（スリープから復帰のため）
- **PostgreSQL 無料 DB は 90日で削除**。本格運用時は有料プランへ
- **admin パスワードを必ず変更**してください（共有前必須）
- **音声ファイルは50MB以下**。長い音声は分割推奨

## 主要画面構成

| ロール | 画面 | できること |
|--------|------|-----------|
| 学習者 | ダッシュボード | 課別の単語数・正答率を一覧 |
| 学習者 | 第N課 学習 | 単語フラッシュカード＋例文 |
| 学習者 | 第N課 クイズ | 4択クイズ |
| 管理者 | 管理ダッシュボード | 学生一覧・課別状況 |
| 管理者 | 第N課 編集 | 単語・例文の追加・削除 |
| 管理者 | 音声アップロード | 課別に音声→自動抽出 |
| 管理者 | 学生詳細 | 個別の単語別進捗 |
