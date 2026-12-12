# ZIP の確認と再梱包

スキルのフォルダーを基準に `scripts/flow_zip.py` を使う。Python の標準ライブラリのみを使用する。引数のファイル名とエントリ名は実際の名前を指定し、作業ファイルと成果物の出力先は書き込み可能な場所にする。

```powershell
python scripts/flow_zip.py inspect .\base.zip
python scripts/flow_zip.py copy-entry .\base.zip 'Microsoft.Flow/flows/<ID>/definition.json' .\definition.json
python scripts/flow_zip.py pack .\base.zip .\new-flow.zip --replace 'Microsoft.Flow/flows/<ID>/definition.json' .\definition.json
python scripts/flow_zip.py inspect .\new-flow.zip
```

`inspect` はエントリ名、サイズ、形式候補を表示し、CRC を確認する。形式候補は名前パターンによる判定なので、エントリの内容は別途確認する。`copy-entry` は指定された 1 ファイルだけを任意の新規パスにコピーする。アーカイブ全体の展開は不要。`pack` の `--replace` は変更するエントリごとに指定する。同じ名前のファイルを置き換え、元の順序と未変更エントリの内容を引き継ぐ。差し替える JSON の構文も確認する。新しいファイル名をルートに追加したりエントリ名を変更したりする場合には、別途パッケージ構造に合わせた手順を使う。

ツールは誤添付への対策として、不正なパスや名前の衝突、暗号化 ZIP、エントリ数が 2,000 超または展開後の合計が 128 MiB 超のアーカイブを扱わない。これは補助ツールの処理上限であり、Power Automate のインポート仕様とは別である。
