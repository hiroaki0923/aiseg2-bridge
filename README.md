# AiSEG2 Bridge for Home Assistant

AiSEG2（Panasonic製エネルギーモニター）とHome Assistantを接続するブリッジ統合。

## 機能

- AiSEG2から電力使用量データを定期的に取得
- Home Assistantネイティブ統合（MQTT不要）
- 総量データ（使用量/購入量/売電量/発電量）の取得
- 回路別の電力使用量（kWh）の取得
- 家全体と回路ごとの今の電力（kW / W）の取得
- 宅配ボックスの荷物の有無と、最後に荷物が届いた時刻の取得
- エラー時の自動リトライとロバストな実行
- Home Assistantのエネルギーダッシュボード対応

## この連携の範囲

AiSEG2は、スマートコスモ（分電盤）などの機器と特定小電力無線でやりとりして情報を集めています。
それらの情報は、ネットワーク上ではAiSEG2からしか取れません。この連携は、そうした情報をAiSEG2から読み取ります。今対応しているのは分電盤の値（電力量と今の電力）と、宅配ボックスの状態です。

次のものは扱いません。

- **エアコン、エコキュート、太陽光発電・蓄電池のパワコンなど、LAN上でECHONET Liteに対応している機器**：ECHONET Liteで機器と直接やりとりする連携（ECHONETLite2MQTTなど）を使ってください。AiSEG2の画面を経由するより速く確かで、同じ機器のセンサーが二重にできることもありません。
- **機器の操作**（電動シャッターなど）：この連携は読み取りだけを行います。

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
- **電力量の更新間隔**: 本日の電力量（kWh）を読む間隔（秒）。デフォルト: 300秒（5分）、30〜3600秒
- **現在の値の更新間隔**: 今の電力（kW / W）と宅配ボックスを読む間隔（秒）。デフォルト: 30秒、10〜3600秒

今の電力は、1回に5つほどのページを読みます。宅配ボックスがあれば、さらに1〜2ページ読みます。間隔を短くすると AiSEG2 への問い合わせが増えるので、必要な分だけ短くしてください。
AiSEG2 側の今の電力はおよそ1分ごとに変わるようで、30秒より短くしてもあまり早くはなりません。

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
| `sensor.aiseg2_bridge_use_kw` | 現在の使用電力 | Power Usage Now |
| `sensor.aiseg2_bridge_gen_kw` | 現在の発電電力 | Power Generation Now |
| `sensor.aiseg2_bridge_c<回路ID>_power` | 回路名 現在の電力 | 回路名 Power Now |
| `binary_sensor.aiseg2_bridge_delivery_box_occupied` | 宅配ボックスの荷物 | Delivery Box Parcel |
| `sensor.aiseg2_bridge_delivery_box_last_arrival` | 宅配ボックスの最終着荷 | Delivery Box Last Arrival |

回路名は、AiSEG2が全角で返す英数字と記号（「Ｗ．Ｉ．Ｃ（2）」など）を半角にして使います。丸数字やカタカナはそのままです。

本日の電力量（kWh）のセンサーは `device_class: energy` で、Home Assistantのエネルギーダッシュボードで使用できます。

今の電力のセンサーは `device_class: power`（`state_class: measurement`）で、自動化のトリガーやグラフに使えます。

- **家全体の今の電力**：AiSEG2のトップ画面「現在の電気」と同じ値です。0.1 kW 刻みです。
- **回路ごとの今の電力**：「回路ごとで使っている電気」の画面の値です。W 単位です。
  - 値が空欄の回路（使っていない回路）は 0 W になります。
  - この画面には回路IDがないので、回路名で突き合わせます。同じ名前の回路（「予備」など）は、どれも同じ値のときだけ値が入り、違うときは「不明」になります。
  - 回路の合計は、家全体の値より小さくなることがあります。
- **読めないとき**：今の電力が読めなくても、電力量のセンサーには影響しません。

宅配ボックスのセンサーは、AiSEG2の「機器コントロール」の画面に宅配ボックスが出ているときだけ作られます。

- **宅配ボックスの荷物**：`device_class: occupancy` です。画面の表示が「荷物なし」ならオフ、「荷物あり」ならオンです。
  それ以外の表示のときは「不明」になり、その表示がログに一度だけ出ます。Issue で教えてもらえると対応できます。
  停電などのあとは、AiSEG2 の表示が実際の荷物とずれることがあります。
- **宅配ボックスの最終着荷**：`device_class: timestamp` で、「着荷履歴」のいちばん新しい日時です。履歴は荷物の有無が変わったときと、5分ごとに読み直します。
- 統合を読み込むときに AiSEG2 が応答しなかった場合、前に宅配ボックスが見つかっていればセンサーは残り、次の更新で読み直します。
  初めて探すときに応答しなかった場合は作られないので、統合を再読み込みしてください。

### 診断情報

不具合を報告するときは、統合のメニューの「診断情報をダウンロード」で取れるファイルを添えてください。
AiSEG2のアドレス、ユーザー名、パスワード、回路名は伏せてあり、回路はIDと値だけが入ります。
宅配ボックスについては、荷物の有無と、着荷時刻が読めているかどうかだけが入ります。着荷時刻そのものは入りません。

## 開発者向け情報

### lint と書式

[ruff](https://docs.astral.sh/ruff/) を使います。設定は `pyproject.toml` にあります。

```bash
ruff check .            # lint（--fix で直せるものは直す）
ruff format .           # 書式を整える
```

ruff を入れていなければ、`uvx ruff check .` のように [uv](https://docs.astral.sh/uv/) 経由でも動きます。

コミットの前に自動で確かめるには、一度だけ次を実行します。

```bash
git config core.hooksPath .githooks
```

### テスト

テストは [pytest-homeassistant-custom-component](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component) で
本物の Home Assistant を動かし、AiSEG2 は respx で作った偽物（Digest 認証つき）を相手にします。Python 3.14 が必要です。

```bash
python3.14 -m venv .venv-test
.venv-test/bin/pip install -r requirements_test.txt
.venv-test/bin/pytest
```

プルリクエストでは GitHub Actions が lint とテストを走らせます。リリースの手順は [.github/workflows/README.md](.github/workflows/README.md) にあります。

## 動作の仕組み

1. AiSEG2のWebインターフェースにHTTP Digest認証でアクセス
2. HTMLをパースして電力データを抽出（家全体の今の電力は、AiSEG2の画面が使っているJSONから読みます）
3. Home Assistantのセンサーとして直接データを提供
4. 電力量と今の電力を、それぞれ設定された間隔で定期的に更新（AiSEG2には一度に1つずつ問い合わせます）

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