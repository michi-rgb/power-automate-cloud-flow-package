# ZIP の確認と再梱包

スキルのフォルダーを基準に `scripts/flow_zip.py` を使う。Python の標準ライブラリのみを使用する。引数のファイル名とエントリ名は実際の名前を指定し、作業ファイルと成果物の出力先は書き込み可能な場所にする。

```powershell
python scripts/flow_zip.py inspect .\base.zip
python scripts/flow_zip.py copy-entry .\base.zip 'Microsoft.Flow/flows/<ID>/definition.json' .\definition.json
python scripts/flow_zip.py pack .\base.zip .\new-flow.zip --replace 'Microsoft.Flow/flows/<ID>/definition.json' .\definition.json
python scripts/flow_zip.py inspect .\new-flow.zip
python scripts/flow_zip.py validate .\new-flow.zip
```

`inspect` は CRC を確認し、エントリ名、サイズ、名前パターンによる形式候補を JSON で表示する。通常のパッケージでは、フロー表示名、トリガー、分岐やループ内を含むアクション、コネクタ、接続参照と、見つかった検証エラーも表示する。

`validate` は通常のパッケージを対象に、同一スコープにある `runAfter` の参照先と循環、マニフェストのフロー ID と依存リソース、存在する接続マップと定義内の接続参照を検査する。検査で見つかったエラーは標準エラーに出力し、終了コードは 1 になる。式の参照とブラウザでの取り込み・実行は別途確認する。

Dataverse ソリューション ZIP は対象外。ルートに `solution.xml` がある場合、すべてのコマンドが対象外と報告し、終了コード 1 で終了する。

`copy-entry` は指定された 1 ファイルだけを任意の新規パスにコピーする。アーカイブ全体の展開は不要。`pack` の `--replace` は変更するエントリごとに指定する。同じ名前のファイルを置き換え、元の順序と未変更エントリの内容を引き継ぐ。差し替える JSON の構文も確認する。新しいファイル名をルートに追加したりエントリ名を変更したりする場合には、別途パッケージ構造に合わせた手順を使う。

ツールは誤添付への対策として、不正なパスや名前の衝突、暗号化 ZIP、エントリ数が 2,000 超または展開後の合計が 128 MiB 超のアーカイブを扱わない。これは補助ツールの処理上限であり、Power Automate のインポート仕様とは別である。
