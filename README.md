# AiSEG2 Bridge for Home Assistant

AiSEG2（Panasonic製エネルギーモニター）とHome Assistantを接続するブリッジ統合。

## 機能

- AiSEG2から電力使用量データを定期的に取得
- Home Assistantネイティブ統合（MQTT不要）
- 総量データ（使用量/購入量/売電量/発電量）の取得
- 回路別の電力使用量（kWh）の取得
- エラー時の自動リトライとロバストな実行
- Home Assistantのエネルギーダッシュボード対応

## 必要要件

- Home Assistant 2025.8.0以降
- AiSEG2へのネットワークアクセス

## インストール

### HACS経由（推奨）

1. HACSで「Custom repositories」を開く
2. リポジトリURL `https://github.com/hiroaki0923/aiseg2-bridge` を追加
3. カテゴリで「Integration」を選択
4. 「AiSEG2 Bridge」をインストール
5. Home Assistantを再起動

### 手動インストール

1. このリポジトリをダウンロード
2. `custom_components/aiseg2_bridge` フォルダを Home Assistantの `custom_components` ディレクトリにコピー
3. Home Assistantを再起動

## 設定

1. Home Assistantの「設定」→「デバイスとサービス」を開く
2. 「統合を追加」をクリック
3. 「AiSEG2 Bridge」を検索して選択
4. AiSEG2の接続情報を入力：
   - **ホスト**: AiSEG2のIPアドレス（例: 192.168.0.216）
   - **ユーザー名**: AiSEG2のログインユーザー名（通常: aiseg）
   - **パスワード**: AiSEG2のログインパスワード

### オプション設定

統合の設定後、「オプション」から以下を変更できます：
- **スキャン間隔**: データ取得間隔（秒）、デフォルト: 300秒（5分）

保存すると統合が自動的に再読み込みされ、新しい間隔で取得を始めます。

### 接続先やパスワードの変更

AiSEG2のIPアドレスやパスワードが変わったときは、統合のメニューから「再設定」を選んで入力し直します。
センサーのエンティティIDと履歴はそのまま引き継がれ、エネルギーダッシュボードの設定も変える必要はありません。

AiSEG2がパスワードを受け付けなくなった場合は、Home Assistantが再認証を求める通知を出します。

### 0.4.x 以前からの更新

0.5.0 では、エンティティとデバイスの内部ID（unique ID）を、IPアドレスから作る方式から設定エントリーのIDから作る方式に変えました。
更新後の最初の起動で自動的に移行され、エンティティIDと履歴は変わりません。
移行後に 0.4.x 以前へ戻すと、設定エントリーが読み込めなくなります。戻すときは、更新前に取った Home Assistant のバックアップから復元してください。

表示に関わる変更もあります。エンティティIDは変わりませんが、名前を自分で付けていないところの表示が変わります。

- 合計値のセンサーの名前が、Home Assistantの言語設定に合わせて表示されるようになりました（日本語なら「本日の購入電力量」など）。
- 回路名の全角の英数字と記号を半角にしました。
- 統合のアイコンが表示されるようになりました（Home Assistant 2026 以降）。

## Home Assistant での表示

統合により、以下のセンサーが自動的に作成されます。名前はHome Assistantの言語設定に合わせて日本語か英語で表示されます：

| エンティティID | 日本語名 | 英語名 |
|---|---|---|
| `sensor.aiseg2_bridge_total_use` | 本日の使用電力量 | Total Energy Today |
| `sensor.aiseg2_bridge_buy` | 本日の購入電力量 | Purchased Energy Today |
| `sensor.aiseg2_bridge_sell` | 本日の売電量 | Sold Energy Today |
| `sensor.aiseg2_bridge_gen` | 本日の発電量 | Generated Energy Today |
| `sensor.aiseg2_bridge_c<回路ID>` | AiSEG2に登録された回路名 | 同左 |

回路名は、AiSEG2が全角で返す英数字と記号（「Ｗ．Ｉ．Ｃ（2）」など）を半角にして使います。丸数字やカタカナはそのままです。

全てのセンサーは `device_class: energy` で、Home Assistantのエネルギーダッシュボードで使用できます。

### 診断情報

不具合を報告するときは、統合のメニューの「診断情報をダウンロード」で取れるファイルを添えてください。
AiSEG2のアドレス、ユーザー名、パスワード、回路名は伏せてあり、回路はIDと値だけが入ります。

## 開発者向け情報

### 開発環境セットアップ

```bash
# Git hooks をセットアップ (コード品質チェック)
./setup-hooks.sh

# 手動でコードチェックを実行
./lint-check.sh

# 自動修正付きでチェック実行
./lint-check.sh --fix

# 特定のファイルのみチェック
./lint-check.sh custom_components/aiseg2_bridge/__init__.py

# 特定のファイルのみ自動修正
./lint-check.sh --fix custom_components/aiseg2_bridge/__init__.py

# または直接修正スクリプトを実行
./lint-fix.sh
```

### テスト

テストは [pytest-homeassistant-custom-component](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component) で
本物の Home Assistant を動かし、AiSEG2 は respx で作った偽物（Digest 認証つき）を相手にします。Python 3.14 が必要です。

```bash
python3.14 -m venv .venv-test
.venv-test/bin/pip install -r requirements_test.txt
.venv-test/bin/pytest
```

### 推奨開発ツール

```bash
# コード品質チェック用
pip install flake8 pylint mypy

# 自動コード整形用
pip install autopep8 black isort

# JSON検証のため
brew install jq  # macOS
# または
apt-get install jq  # Linux
```

### コードチェック・修正機能

#### チェック内容
- Python構文エラーチェック
- flake8による品質チェック
- Home Assistant固有パターンの検証
- manifest.json妥当性検証

#### 自動修正機能
- **autopep8**: PEP8準拠の自動整形
- **black**: 統一されたコードスタイル適用
- **isort**: import文の自動ソート
- **手動修正**: 空白、改行、基本的なスタイル問題
- **バックアップ**: 修正前の自動バックアップ作成

## 動作の仕組み

1. AiSEG2のWebインターフェースにHTTP Digest認証でアクセス
2. HTMLをパースして電力データを抽出
3. Home Assistantのセンサーとして直接データを提供
4. 設定された間隔で定期的にデータを更新

## トラブルシューティング

### 統合の追加でエラーが発生する場合

- AiSEG2のIPアドレスが正しいか確認
- ユーザー名とパスワードが正しいか確認
- Home AssistantからAiSEG2にネットワーク接続できるか確認

### センサーが「利用不可」になる場合

- AiSEG2の電源が入っているか確認
- ネットワーク接続を確認
- ログを確認（設定→システム→ログ）

### データが取得できない場合

- AiSEG2のファームウェアバージョンによってはWebインターフェースが異なる可能性があります
- ログでHTTPエラーやタイムアウトをチェック

## ログの確認

Home Assistantの「設定」→「システム」→「ログ」でエラー詳細を確認できます。
統合は詳細なログ出力に対応しており、問題の特定が容易です。

## 免責事項

**重要:** 本ツールはAiSEG2デバイスのWebインターフェースに定期的にアクセスしてデータを取得します。これにより、AiSEG2デバイスに負荷がかかる可能性があります。

- 本ツールの使用は自己責任でお願いします
- AiSEG2デバイスへの過度なアクセスは機器の動作に影響を与える可能性があります
- 適切な実行間隔を設定し、デバイスへの負荷を最小限に抑えてください
- 本ツールの使用によって生じたいかなる損害についても、作者は責任を負いません
- AiSEG2は株式会社パナソニックの製品であり、本ツールは非公式のものです

## ライセンス

Apache-2.0 License