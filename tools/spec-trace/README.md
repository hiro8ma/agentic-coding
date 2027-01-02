# spec-trace

仕様のファイルに書いた規則の ID と、その ID に触れるテストを結ぶ
テストのない規則と、どの仕様にもない ID への参照を出す
仕様とテストのパスにレベル（単体 / 結合 / 総合）を付けると、期待するレベルのテストが触れていない規則も出す
ID で結ぶだけで、テストが規則を確かめているかは見ない
判定は決まった規則で行い、LLM は使わない
Python 3.9以降の標準ライブラリだけで動く

## なぜ作ったか

エージェントとの会話で決めた規則は、会話が終わると読めなくなる
「送料無料は税込で判定する」と決めても、次のセッションのエージェントはそれを知らないまま、税抜で判定する実装を書きうる

規則は2つの場所に残す

| 置き場所 | 役目 |
|---|---|
| 仕様のファイル | 規則と理由を書く。なぜその判定なのかを、後から読める |
| テスト | 規則に反した変更を見つける。人が見ていなくても落ちる |

2つを同じ ID で結ぶ
テストの docstring か名前に `SHIP-1` と書いておくと、テストが落ちたときの出力に ID が出る
エージェントは ID で仕様のファイルを引き、規則と理由を読んでから直せる

この結び目は、規則を足したときや、仕様から規則を消したときに切れる
この道具は、切れた結び目を毎回同じ手順で数える

- テストのない規則（仕様に書いたが、どのテストも ID に触れない）
- どの仕様にもない ID への参照（仕様から消した規則を、テストがまだ指している）

同じリポジトリの `tools/harness-inventory` の分け方では、行動の後に決まった規則で確かめる sensor / computational にあたる

## 読むもの

### 仕様

| 場所 | 中身 |
|---|---|
| `ROOT/specs/**/*.md` | 仕様のファイル。SpecKit の `specs/` も含む |
| `ROOT/.steering/*/requirements.md` | [spec-workflow スキル](../../skills/spec-workflow/SKILL.md)の、作業ごとの要求 |

`--spec` を付けると、既定の場所を読まず、渡したファイルかディレクトリ（下の階層の `*.md`）だけを読む
`specs/` と `--spec` のディレクトリの下でも、下の「テスト」と同じディレクトリを飛ばす

箇条書き（番号付きとチェックボックスを含む）と見出しの先頭にある ID を、規則の定義として読む

| 書き方 | 例 | 接頭辞 |
|---|---|---|
| 角括弧で囲む | `- [SHIP-1] 送料無料` / `## [RET-2] 返品` | 英大文字で始まる、英大文字と数字の並び |
| 角括弧なし | `- AC-1: WHEN ...` / `- AC1 ...` / `- **AC-2**:` / `` - `AC-3` `` / `### AC-4` | `AC` と、`--prefix` で足した接頭辞だけ |

- `AC1` と `AC-01` は `AC-1` に揃える
- 角括弧のない形を `AC` に限るのは、`- UTF-8 で保存する` や `- GPT-4 を使う` を規則に数えないため
- 文の途中の ID と、フェンスの中は読まない
- リンクの文（`- [RFC-2119](https://example.com/rfc)`）は、ID の形でも読まない
  - spec-workflow スキルの[要求のテンプレート](../../skills/spec-workflow/assets/steering-requirements-template.md)は、説明の文に `AC-1` があるが、書き込む前の状態では規則0件になる
- 規則の文は、同じ行の ID の後ろの文
  - 空なら、次の行から、空行か次の項目か見出しの前までを読む
  - 見出しの下のフェンスに書いた `WHEN ...` / `THE SYSTEM SHALL ...` も読む

### テスト

既定では、ROOT の下の、名前が次の形のファイルを読む

`test_*.py` / `*_test.py` / `*_test.go` / `*.test.ts` / `*.spec.ts` / `*.test.tsx` / `*.spec.tsx` / `*.test.js` / `*.spec.js`

- `.` で始まるディレクトリと、`node_modules` / `vendor` / `venv` / `dist` / `build` / `target` / `coverage` / `__pycache__` / `fixtures` / `testdata` を飛ばす
- `--tests` を付けると、渡した glob（ROOT からの相対）に当たるファイルだけを読み、ディレクトリを飛ばさない
- 仕様として読んだファイルは、テストとして読まない

テストの中では、仕様が定義する接頭辞と `--prefix` の接頭辞の ID だけを探す
コメント / docstring / 文字列 / 関数名のどこに書いてもよい

| 形 | 例 | 大文字と小文字 |
|---|---|---|
| `-` で区切る | `# SHIP-1 の境界` / `it("RET-1 返品できる")` / `t.Run("AC-2 外す")` | 区別しない |
| `_` で区切る | `def test_ship_1_free()` / `func TestSHIP_1(t *testing.T)` | 区別しない |
| 区切らない | `func TestAC1AddsFee(t *testing.T)` / `def test_SHIP1()` | 区別する |

- ID の前は、行頭 / 英数字でない文字 / `Test` の直後のどれか。`_` と和文の文字は区切りに数える
- `XSHIP-1` と `LatestAC1` は数えない。`SHIP-10` は `SHIP-10` に数え、`SHIP-1` には数えない
- 区切らない形だけ大文字と小文字を区別するのは、`ac12ef` のような小文字の16進に当てないため
- 接頭辞を仕様のものに限るのは、`UTF-8` / `SHA-256` / `ISO-8601` を、どの仕様にもない ID への参照に数えないため

## 出力

`fixtures/drift` に流した出力は次のとおり

```text
$ python3 tools/spec-trace/spec_trace.py tools/spec-trace/fixtures/drift
# spec-trace

ルート tools/spec-trace/fixtures/drift
読んだ仕様3件 / テスト2件
規則4件のうち、テストが ID で参照する規則2件（50.0%）
テストのない規則2件
どの仕様にもない ID への参照1件
複数の場所で定義された ID 1件

ID で結ぶだけで、テストが規則を確かめているかは見ない

## 規則とテスト

| ID | 仕様 | 規則 | テスト |
|---|---|---|---|
| AC-1 | .steering/20261101-gift-wrap/requirements.md:9 | WHEN 利用者がギフト包装を選ぶ THE SYSTEM SHALL 包装料30… | gift_wrap_test.go:5 |
| AC-2 | .steering/20261101-gift-wrap/requirements.md:10 | WHEN 利用者がギフト包装を外す THE SYSTEM SHALL 包装料を合… | なし |
| AC-1 | .steering/20261105-coupon/requirements.md:9 | WHEN 利用者が期限の切れたクーポンを使う THE SYSTEM SHALL … | gift_wrap_test.go:5 |
| RET-1 | specs/returns.md:5 | 受け取りから30日以内の注文は返品できる | returns.test.ts:5 |
| RET-2 | specs/returns.md:7 | セールの商品は返品できない | なし |

## テストのない規則

- AC-2 .steering/20261101-gift-wrap/requirements.md:10「WHEN 利用者がギフト包装を外す THE SYSTEM SHALL 包装料を合…」
- RET-2 specs/returns.md:7「セールの商品は返品できない」

## どの仕様にもない ID への参照

- RET-3 returns.test.ts:9「it("RET-3 返品の送料は店が持つ", () => {」

## 複数の場所で定義された ID

- AC-1 .steering/20261101-gift-wrap/requirements.md:9 / .steering/20261105-coupon/requirements.md:9
```

- パスは ROOT からの相対で出す
- 規則の件数は ID の数で、表の行は定義の場所の数
  - 同じ ID の定義が2つあると、表に2行出て、件数は1件になる
- 割合は、テストが ID で参照する規則の数を、規則の数で割ったもの
- テストの欄は `ファイル:行` で、同じファイルの行はカンマでつなぐ
- 規則の文は40文字で切る

`--json` を付けると、次の形で出す

| キー | 中身 |
|---|---|
| `root` / `spec_files` / `test_files` | 読んだルートとファイル |
| `summary` | `rules`（ID の数）/ `tested` / `coverage`（0から1。規則が無ければ null）/ `untested` / `stale` / `duplicated` |
| `rules` | 定義ごとの `id` / `file` / `line` / `text`（切らない文）/ `tests`（`file` と `line`） |
| `untested` | テストのない規則の定義 |
| `stale` | どの仕様にもない ID への参照の `id` / `file` / `line` / `text`（その行） |
| `duplicates` | 複数の場所で定義された ID と、その場所 |

| 終了コード | 意味 |
|---|---|
| 0 | テストのない規則も、どの仕様にもない参照も、複数の場所で定義された ID も、期待するレベルのテストがない規則もない。`--report-only` を付けたときも0 |
| 1 | どれかがある |
| 2 | ROOT がディレクトリでない / `--spec` のパスが無い / `--tests` が絶対のパス / `--prefix` の形が違う / `--spec-level` か `--test-level` の形が違う / `--spec-level` のレベルに当たる `--test-level` が無い |

複数の場所で定義された ID があると、終了コードは1になる（2027-01-02から。それまでは件数を出すだけで0だった）
番号が重なると、片方の規則のテストがもう片方にも結ばれ、テストのない規則が「参照あり」になるため
期待するレベルのテストがない規則は、`--spec-level` を渡したときだけ出る

## テストのレベル

上の出力は、どのテストが ID に触れても、規則とテストが結べていると数える
要求の規則を単体テストだけが指していても、結べていると数える
V字モデルでは、要件定義を総合テストで、基本設計を結合テストで、詳細設計を単体テストで確かめる

`--spec-level` で仕様のファイルに期待するレベルを、`--test-level` でテストのファイルにレベルを付けると、規則ごとに、期待するレベルのテストが ID に触れているかを見る

```bash
python3 tools/spec-trace/spec_trace.py \
  --spec-level 'specs/requirements.md=system' \
  --spec-level 'specs/basic-design.md=integration' \
  --spec-level 'specs/detailed-design.md=unit' \
  --test-level 'tests/unit/*=unit' \
  --test-level 'tests/integration/*=integration' \
  --test-level 'tests/e2e/*=system'
```

- 形は `PATTERN=LEVEL`。LEVEL は `unit`（単体）/ `integration`（結合）/ `system`（総合）のどれか
- PATTERN は、ROOT からの相対のパスに Python の fnmatch で当てる
  - `*` は `/` もまたぐ。`tests/unit/*` は `tests/unit/cart/test_a.py` にも当たる
  - `--tests` の glob では `*` は `/` をまたがないので、読み方が違う
  - ファイル名で分けてもよい（`*_integration_test.go=integration`）
- 1つのファイルに複数のパターンが当たるときは、先に渡したものを使う
- `--test-level` はテストを分けるだけで、読むテストを増やさない。`*.e2e.ts` のように既定の形でないテストは `--tests` でも渡す
- 仕様の側をファイルの場所で分けるのは、接頭辞が層ではなく機能を表すため（`[GIFT-1]` / `[COUPON-1]`）
  - 接頭辞で渡すと、作業を足すたびに引数が要り、足し忘れた接頭辞の規則はレベルを見ないまま通る
  - `.steering/*/requirements.md=system` なら、作業ごとの要求をまとめて渡せる

`fixtures/levels` に流した出力は次のとおり
引数を付けなければ、4件とも結べていると数え、終了コード0を返す

```text
$ python3 tools/spec-trace/spec_trace.py \
  --spec-level 'specs/requirements.md=system' \
  --spec-level 'specs/basic-design.md=integration' \
  --spec-level 'specs/detailed-design.md=unit' \
  --test-level 'tests/unit/*=unit' \
  --test-level 'tests/integration/*=integration' \
  --test-level 'tests/e2e/*=system' \
  tools/spec-trace/fixtures/levels
# spec-trace

ルート tools/spec-trace/fixtures/levels
読んだ仕様3件 / テスト3件
規則4件のうち、テストが ID で参照する規則4件（100.0%）
テストのない規則0件
期待するレベルのテストがない規則1件
どの仕様にもない ID への参照0件
複数の場所で定義された ID 0件
期待するレベルの決まらない規則0件
レベルの決まらないテスト0件

ID で結ぶだけで、テストが規則を確かめているかは見ない
テストのレベルはパスで決め、テストの中身は見ない

## レベルごとの集計

| レベル | 期待する規則 | そのレベルのテストが触れる規則 | テストのファイル |
|---|---|---|---|
| unit | 1 | 1 | 1 |
| integration | 1 | 1 | 1 |
| system | 2 | 1 | 1 |

## 規則とテスト

| ID | 仕様 | 規則 | レベル | テスト |
|---|---|---|---|---|
| API-1 | specs/basic-design.md:5 | 注文を確定する API は、在庫を引き当てられなければ409を返し、注文を作らな… | integration | tests/integration/test_order_api.py:12（integration） |
| CALC-1 | specs/detailed-design.md:5 | 税込の合計は、税抜の合計に1.1を掛け、1円未満を切り捨てる | unit | tests/unit/test_pricing.py:12（unit） |
| REQ-1 | specs/requirements.md:5 | 税込の合計が5,000円以上の注文は、送料0円で確定できる | system | tests/unit/test_pricing.py:16（unit） |
| REQ-2 | specs/requirements.md:6 | 在庫のない商品は、カートに入れられない | system | tests/e2e/checkout.spec.ts:3（system） |

## 期待するレベルのテストがない規則

- REQ-1 specs/requirements.md:5「税込の合計が5,000円以上の注文は、送料0円で確定できる」期待するレベルは system、触れるテストは tests/unit/test_pricing.py:16（unit）
```

- 期待するレベルのテストがない規則は、テストは ID に触れるが、期待するレベルのテストが1つも触れない規則
  - 別のレベルのテストか、レベルの決まらないテストだけが触れる規則が入る
  - どのテストも触れない規則は、今までどおりテストのない規則にだけ数える
- `--spec-level` のどのパターンにも当たらない仕様の規則は、期待するレベルの決まらない規則に数え、レベルを見ない
- 件数は、テストのない規則と同じく ID の数
- 期待するレベルの決まらない規則と、レベルの決まらないテストの件数も出す。パターンを打ち間違えると、ここが増える
- `--test-level` だけを渡すと、テストのレベルと集計を出し、期待するレベルのテストがない規則は出さない
- `--spec-level` と `--test-level` のどちらも渡さなければ、出力も終了コードも今までと同じ

`--json` では、`--spec-level` か `--test-level` を渡したときだけ、次のキーを足す

| キー | 中身 |
|---|---|
| `summary` の中 | `untested_at_level`（期待するレベルのテストがない規則の ID の数）/ `unleveled_rules`（期待するレベルの決まらない規則の ID の数）/ `unleveled_tests`（レベルの決まらないテストのファイルの数） |
| `levels` | 使ったレベルごとの `rules`（期待する規則の ID の数）/ `tested`（そのレベルのテストが触れる規則の ID の数）/ `test_files` |
| `rules[].level` / `rules[].tests[].level` | 期待するレベルと、テストのレベル。決まらなければ null |
| `untested_at_level` | 期待するレベルのテストがない規則の定義。`rules` の要素と同じ形 |

## 使う

```bash
python3 tools/spec-trace/spec_trace.py
python3 tools/spec-trace/spec_trace.py --json . > trace.json
python3 tools/spec-trace/spec_trace.py --spec docs/rules.md --tests 'tests/**/*.py'
python3 tools/spec-trace/spec_trace.py --prefix FR
python3 tools/spec-trace/spec_trace.py --report-only
python3 tools/spec-trace/spec_trace.py --spec-level '.steering/*/requirements.md=system' --test-level 'e2e/*=system'
```

| 引数 | 動き |
|---|---|
| `ROOT` | リポジトリのルート。既定は `.` |
| `--spec PATH` | 読む仕様のファイルかディレクトリ。ROOT からの相対。何度でも付けられる |
| `--tests GLOB` | 読むテストの glob。ROOT からの相対。何度でも付けられる |
| `--prefix NAME` | ID の接頭辞として扱う名前。角括弧のない形も仕様から読み、定義が無くてもテストで探す。SpecKit の `- **FR-001**: ...` は `--prefix FR` で読む |
| `--spec-level PATTERN=LEVEL` | 仕様のファイルのパスのパターンと、そこに書いた規則に期待するテストのレベル。何度でも付けられる |
| `--test-level PATTERN=LEVEL` | テストのファイルのパスのパターンと、そのテストのレベル。何度でも付けられる |
| `--json` | JSON で出す |
| `--report-only` | 見つけても終了コード0を返す |

### CI と Claude Code の hook

CI では、テストと同じ job に `python3 tools/spec-trace/spec_trace.py` の段を足す
見つけると終了コード1で段が落ちる
テストのない規則がすでに多いうちは、`--report-only` を付けて件数だけを出し、0件にしてから外す

Claude Code では、Stop の hook で、エージェントが答えを返す前に流せる

- Stop の hook は、終了コード2で標準エラーの文を返すか、終了コード0で `decision` が `block` の JSON を返すと、その文を Claude に渡して答えを止める
  - 終了コード1では止まらない。spec-trace は見つけたときに1を返すので、そのままでは止まらない
  - spec-trace の終了コードが1のときだけ、出力を止める理由として返す短いラッパーを挟む。入力の誤りの2では止めない
- 標準入力の `stop_hook_active` が true のときは、流さずに通す
  - 止めた後の答え直しをまた止め、抜けられなくなるのを防ぐため
- テストのない規則が残っている間は、関係のない作業の答えも毎回止まる
  - 先に CI で0件にしてから入れる

## テスト

```bash
python3 -m unittest discover -s tools/spec-trace
```

fixture は架空の店のリポジトリで、実在の組織や人の情報は含まない
26件のテスト（60件のサブテスト）が Python 3.9.6と3.15.0で通り、ruff check と ruff format で確かめた

`fixtures/` には `__init__.py` を置かない
fixture のテスト（`fixtures/shop/test_shipping.py`）は discover に拾われず、この道具のテストの中から読み込み、正しい実装と変異の両方に対して流す

次のように壊すと、テストが落ちることも確かめた
壊した実装は、リポジトリの外の複製で試した

| 壊したところ | 落ちたテスト |
|---|---|
| `_` を ID の前の区切りに数えない | 参照の形（`test_ship_1` / 区切らない大文字） |
| `Test` の直後を ID の前の区切りに数えない | 参照の形（Go の `TestAC1` / `TestSHIP_1`）/ drift の fixture / Markdown の出力 |
| 区切らない形も大文字と小文字を区別しない | 参照の形（区切らない小文字） |
| `-` と `_` の形も大文字と小文字を区別する | 参照の形（`test_ship_1`） |
| 番号を数として揃えない | 定義の形（`AC-01`）/ `--prefix` の定義 |
| フェンスを読み飛ばさない | 定義の形（フェンスの中 / 下げたフェンス） |
| 箇条書きの途中の ID も読む | 定義の形（箇条書きの途中） |
| リンクの文も ID として読む | 定義の形（リンクの文） |
| 段落の行も読む | 定義の形（段落の中） |
| 角括弧のない ID を、接頭辞を問わず読む | 定義の形（別の接頭辞 / AC で始まる別の語）/ `--prefix` の定義 |
| 定義の無い接頭辞もテストで探す | 参照の形（定義の無い接頭辞 / 前に英字 / `TestSHIP_1`）/ 既定の場所 / shop の fixture |
| 見出しや箇条書きだけの規則で、次の行を読まない | 規則の文（見出しの下のフェンス / 下げた行）/ drift の fixture |
| 同じ ID の定義を1つにまとめる | drift の fixture / Markdown の出力 |
| 見つけても終了コード0を返す | drift の fixture / Markdown の出力 / `--prefix` の参照 / `--spec` と `--tests` / 番号の重なり |
| 複数の場所で定義された ID を、終了コードに含めない | 番号の重なり（作業ごとに `AC-1` へ戻す / 1つの仕様の中） |
| `--report-only` でも1を返す | `--report-only` |
| 既定の探索で `fixtures` と隠しディレクトリを読む | 既定の場所 |
| `--spec` を付けても既定の場所を読む | `--spec` と `--tests` |
| fixture の見分けるテストの入力を、税抜10,000円にする | 変異を見分けるテスト |
| fixture の税込の1円未満を、四捨五入にする | fixture の計算 / 変異を見分けるテスト |
| 期待するレベルを見ず、どのテストが触れても数える | levels の fixture / レベルの Markdown / 指摘の範囲（レベルの決まらないテストだけ / 先に渡したパターン） |
| レベルの決まらないテストを、期待するレベルに数える | 指摘の範囲（レベルの決まらないテストだけ） |
| どのテストも触れない規則も、期待するレベルのテストがない規則に入れる | 指摘の範囲（テストのない規則） |
| 期待するレベルの決まらない規則も見る | 指摘の範囲（レベルの決まらない規則）/ レベルの決まらない件数 / `--test-level` だけ |
| 後に渡したパターンを優先する | 指摘の範囲（先に渡したパターン） |
| `*` が `/` をまたがない | 指摘の範囲（`*` は `/` をまたぐ） |
| 期待するレベルのテストがない規則を、終了コードに含めない | levels の fixture / レベルの Markdown |
| レベルの引数が無くても、レベルのキーを出す | 引数が無いときのキー / shop と drift の fixture |
| 3つ以外のレベルを受け付ける | 入力の誤り（3つのどれでもない） |
| `--spec-level` のレベルに当たる `--test-level` が無くても通す | 入力の誤り（当たる `--test-level` がない） |
| 絶対のパスのパターンを受け付ける | 入力の誤り（`--test-level` が絶対のパス） |
| 仕様にテストのパターンを当てる | levels の fixture / レベルの Markdown / 指摘の範囲 / レベルの決まらない件数 |
| 集計で、どのレベルのテストが触れても数える | levels の fixture / レベルの Markdown |
| レベルの決まらない規則の件数を、決まった規則で数える | levels の fixture / レベルの決まらない件数 / `--test-level` だけ |
| レベルの決まらないテストの件数を、決まったテストで数える | levels の fixture / レベルの決まらない件数 / `--test-level` だけ |
| Markdown に、期待するレベルのテストがない規則の節を出さない | レベルの Markdown |
| Markdown のテストの欄に、テストのレベルを付けない | レベルの Markdown |
| 期待するレベルのテストが1つ触れればよいところを、触れるテストのすべてに求める | 指摘の範囲（1つでも触れれば指摘しない） |
| `PATTERN=LEVEL` の形を検査しない | 入力の誤り（`=` がない / PATTERN が空 / 3つのどれでもない） |
| 空の PATTERN を受け付ける | 入力の誤り（PATTERN が空） |
| 既定で読むテストの形から `*.spec.ts` を外す | 既定の場所 / levels の fixture（引数なし / 引数あり）/ レベルの Markdown / `--test-level` だけ / 指摘の範囲 |

## 限界

### ID で結んでも、テストが規則を押さえているとは限らない

`fixtures/shop` の仕様は、規則 `SHIP-1` を1つだけ持つ

```markdown
- [SHIP-1] 注文の合計が5,000円以上なら送料無料。合計は税込で判定する
  - 税込の合計は、税抜の合計に1.1を掛け、1円未満を切り捨てる。商品ごとではなく、注文の合計に1回だけ掛ける
```

2つのテストが docstring で `SHIP-1` に触れるので、spec-trace は100%と出し、終了コード0を返す

```text
$ python3 tools/spec-trace/spec_trace.py tools/spec-trace/fixtures/shop
（中略）
規則1件のうち、テストが ID で参照する規則1件（100.0%）
（中略）
| SHIP-1 | specs/shipping.md:5 | 注文の合計が5,000円以上なら送料無料。合計は税込で判定する | test_shipping.py:20,25 |
```

規則を押さえているのは、そのうち1つだけ

| テスト | 入力（税抜） | 税込（切り捨て） | 正しい実装 | 税抜で判定する変異 |
|---|---|---|---|---|
| `test_free_from_tax_included_5000` | 4,546円 / 4,545円 | 5,000円 / 4,999円 | 通る | 落ちる |
| `test_free_for_large_order` | 10,000円 | 11,000円 | 通る | 通る |

- 税抜10,000円は、税込で読んでも税抜で読んでも5,000円以上なので、どちらの実装でも通る
- このテストだけを残しても、spec-trace の出力は100%のまま変わらない。この道具のテストで確かめた
- 境界の税抜4,545円は、四捨五入なら4,999.5円が5,000円になって送料無料になるので、切り捨てとの違いも見分ける

変異に対して流すと、見分けるテストだけが落ち、docstring の ID が出力に出る

```text
$ cd tools/spec-trace/fixtures/shop
$ SHIPPING_IMPL=shipping_mutant python3 -m unittest
.F
======================================================================
FAIL: test_free_from_tax_included_5000 (test_shipping.FreeShippingTest.test_free_from_tax_included_5000)
SHIP-1 税抜4,546円は税込5,000円で無料、税抜4,545円は税込4,999円で有料
----------------------------------------------------------------------
（中略）
AssertionError: False is not true : 税込5,000円は送料無料
```

テストが規則を押さえているかは、変異テスト（mutation testing）で確かめる

- 実装を少しずつ壊し（`>=` を `>` にする、税込を税抜にする）、落ちるテストがあるかを見る
- 道具には、Python の mutmut、JavaScript と TypeScript の StrykerJS などがある
- spec-trace は ID の結び目を見て、変異テストはテストの中身を見る。2つを合わせて使う

### レベルを付けても、テストが規則をそのレベルで確かめているとは限らない

- テストのレベルは、ファイルのパスだけで決める
  - `tests/e2e/` のテストが、実際に画面や API の入口から通しているかは見ない。部品を1つだけ呼ぶテストでも、`tests/e2e/` に置けば総合テストに数える
- 期待するレベルのテストが ID に触れても、上の税抜10,000円のテストのように、規則を押さえていないことがある。レベルが合っていることと、テストが規則を確かめていることは別
- 1つのテストのファイルは、1つのレベルにしか数えない。単体と結合のテストを1つのファイルに混ぜると、片方に寄せて数える
- 1つの規則に期待するレベルは1つ。要求の規則を総合テストと結合テストの両方で確かめているかは見ない
- 期待するレベルの決まらない規則は、件数に出すが終了コードには含めない。`--spec-level` のパターンから漏れた仕様のファイルの規則は、レベルを見ないまま終了コード0で通る
- 仕様の側も、ファイルの場所でレベルを決める。要求のファイルに計算の細かい規則を書くと、総合テストを期待する
  - 単体テストで確かめたい規則は、詳細設計のファイルに移すか、`--spec-level` のパターンを分ける

### そのほか

- ID の参照は語の一致で見る
  - テストのファイルのどこに書いても数え、その行がテストの中かは見ない。ヘルパーのコメントや import の行でも数える
  - テストが skip されていないか、実際に流れるかは見ない
- 同じ ID を複数の場所で定義すると、どの定義の規則かを区別しない
  - 作業ごとに `AC-1` から振ると、`.steering` の作業が2つ以上あるときに `AC-1` が重なる
  - `fixtures/drift` では、クーポンの `AC-1` も、ギフト包装のテストで「参照あり」になる
  - 重ならないようにするには、機能ごとに角括弧の接頭辞を付け（`[GIFT-1]` / `[COUPON-1]`）、同じ機能への追加は番号の続きから振る。spec-workflow スキルの要求のテンプレートは、2027-01-02からこの振り方にした
- 仕様から消した接頭辞の参照は、`--prefix` で渡さないと探さない
- 角括弧のない ID は、`AC` と `--prefix` の接頭辞しか読まない。`- SHIP-1: ...` は `--prefix SHIP` が要る
- 表の行（`| AC-1 | ... |`）と段落の行の ID は、定義として読まない
- フェンスのほかは飛ばさない。HTML のコメントの中の ID も定義として読む
- 4字下げのコードブロックと、下線で書く見出しは扱わない

## 確かめていないこと

- CI と Claude Code の Stop の hook に入れたときの動き
  - ラッパーは書いていない。hook の入出力は、公式の文書と、同じリポジトリの `tools/ref-link-check` の説明に合わせて書いた
- 実在のリポジトリの仕様とテストで、取りこぼしと誤検知がどれだけあるか
  - 仕様5,157件とテスト6,068件のあるリポジトリで1回走らせた。`AC-n` の規則は4,923行あったが、作業ごとに `AC-1` から振り直すので ID は34種類しかなく、27種類が複数の場所で定義されていた
  - テストの `AC1` は自分の要求の AC-1 を指すつもりで書かれていたが、道具は同じ番号を持つ無関係の仕様とも結んだ。割合（17.6%）は意味を持たず、重複の一覧のほうが問題を示した
  - 取りこぼしの件数は数えていない
- SpecKit の `specs/` の実物での動き。`--prefix FR` で `- **FR-001**: ...` を読むことは、テストの例で確かめた
- `fixtures/drift` の Go と TypeScript のテストは読むだけで、流していない
- `fixtures/levels` のテストも読むだけで、流していない。中で読み込む `shop` のモジュールは無い
- レベルを付けて、実在のリポジトリで走らせたことはない。パターンの書きやすさと、期待するレベルのテストがない規則の件数は見ていない

## 参照資料

- 教材（規則を仕様のファイルに書き、テストと ID で結ぶ例）
- [spec-workflow スキル](../../skills/spec-workflow/SKILL.md)
- [Claude Code の hooks](https://code.claude.com/docs/en/hooks)（Stop の hook の終了コードと decision control）
