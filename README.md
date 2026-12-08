# aegis-lib-fdma-py

消防庁の被害報 (災害情報) の取り込みライブラリ (Python 版)。
消防庁「災害情報」ページに災害ごとに掲載される被害報 PDF を
解釈し、人的・住家被害、避難指示等の状況、災害対策本部等の
設置状況を構造化する。Aegis ハブの22番目の種別 `fdma-report`
の種別ライブラリ (ハブへの組み込みは別段で行う)。

Node 版 `aegis-lib-fdma` の Python 移植で、標準ライブラリ
のみで実装している (PDF 抽出も zlib を使う最小解釈器を
内蔵)。公開 API は Node 版と揃え、同一フィクスチャに対する
出力の一致を契約テストで固定している (二言語方針は
`https://github.com/aegis-app/aegis-lib-core/blob/main/SPLIT-PLAN.md` §7)。

- 変換 (`convert`): 索引 HTML の解釈と、被害報 PDF の座標
  ベース解釈。解釈健全性 (parse-health) を満たさない文書は
  `ok=False` を返す
- 巡回 (`source`): `FdmaSource.fetch_snapshots()` が災害
  ごとの下書き (FdmaDraft) と、健全に取得できた災害の集合
  (fetched_scopes) を返す。索引の失敗は FdmaSourceError
  として全体を見送り、災害単位の失敗はその災害だけを見送る
- 型 (`types`): `FdmaEvent` / `FdmaDraft` ほか。属性は
  snake_case で、`to_dict()` が Node 版と同一の camelCase
  辞書を返す

依存: `aegis-lib-core` (Python 版 aegis-lib-core-py。取得・
ログ)

設計とイベントモデル: `DESIGN.md`

## 使い方

```python
from aegis_lib_fdma import FdmaSource

snapshots = FdmaSource().fetch_snapshots()
for draft in snapshots.drafts:
    print(draft.title_core, draft.report_no, draft.damage.total.deaths)
```

```ts
// Node 版 (aegis-lib-fdma)
import { FdmaSource } from "aegis-lib-fdma";

const snapshots = await new FdmaSource().fetchSnapshots();
for (const draft of snapshots.drafts) {
  console.log(draft.titleCore, draft.reportNo, draft.damage.total.deaths);
}
```

## テスト

```sh
python -m unittest discover -s tests   # 21件、実フィクスチャ使用
```

フィクスチャは 2026-12-03 に実際に取得した索引 HTML と
被害報 PDF (出典は tests/fixtures/fdma/CAPTURE.md)。
