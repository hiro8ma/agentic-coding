# escalation-check

エージェントが作った変更を、自動で先へ進めてよいか、人に回すかを、変更が触ったパスと変更の量だけで決める検査
2つの git の ref を比べ、設定に書いたパスの規則と上限に当たれば人に回す
判定できないときも人に回す
Python 3.9以降の標準ライブラリと git だけで動く

## なぜパスと量で決めるか

エージェントが多くの変更を出すと、どれを人が見るかを決める工程が要る
この判定をエージェントに任せると、同じ変更でも回によって答えが変わり、作った役が「小さな変更なので確認は要らない」と自分で決めてしまうこともある
そこで、判定を決まった手順に置き、同じ差分には毎回同じ答えを返す

パスは、間違えたときに戻すのが難しい変更を表す
依存の定義を変えると、取り込むコードそのものが変わる
DB の移行は、本番のデータに一度流すと戻せないことがある
CI やエージェントの設定を変えると、検査そのものやエージェントの権限が変わる

量は、人が差分を読んで確かめられる大きさを表す
上限は、チームが1件の確認にかけられる時間から決める

## 止めるものと止めないもの

| 見るもの | 人に回す条件 |
|---|---|
| パス | 設定の `rules` のどれかに、変更したファイルのパスが当たる |
| この道具の設定 | 設定のファイルを書き換える / 消す / 動かす（設定に書かなくても常に回す） |
| ファイルの数 | 変更したファイルの数が `max_changed_files` を超える |
| 行の数 | 足した行と消した行の合計が `max_changed_lines` を超える |
| バイナリのファイルの数 | 行の数を測れないファイルの数が `max_binary_files` を超える |
| 判定の失敗 | 設定や git の誤りで判定できない |

止めないもの

- 中身の危険は見ない
  - 規則に当たらないパスに、秘密の値や危ない処理を書いても止めない
  - 中身はテスト、静的解析、レビューで確かめる
- 変更の正しさは見ない
  - 人に回さないと判定した変更も、テストと検査を通す前提で使う
- commit していない変更は見ない
  - 比べるのは2つの ref の間だけ

## 出力と終了コード

| 終了コード | 意味 | 出し先 |
|---|---|---|
| 0 | 人に回さない | stdout |
| 1 | 人に回す | stdout |
| 2 | 判定できないので人に回す（設定の誤り、git の失敗、引数の誤り、内部の誤り） | stderr |

- 0を返すのは、判定を最後まで終え、どの条件にも当たらなかったときだけ
  - 呼び出す側は、0以外をすべて「人に回す」として扱う
- 規則ごとに当たったファイルを20件まで並べ、残りは件数だけを書く

人に回すとき

```text
escalation-check: 人に回す
- 比べた範囲: main...work（2755cb920a4d..8da0c17177b6）
- 変更: ファイル2件（うちバイナリ0件） / 行 +3 -0
当たった規則:
- 依存の定義
  - go.mod
```

人に回さないとき

```text
escalation-check: 人に回さない
- 比べた範囲: main...docs-only（2755cb920a4d..e5f34d614ca6）
- 変更: ファイル1件（うちバイナリ0件） / 行 +2 -0
- 当たった規則はない
```

判定できないとき

```text
escalation-check: 判定できないので人に回す
- 理由: --base の 'origin/main' を commit として読めない
```

## 設定

JSON のファイルに書く
例は [config.example.json](config.example.json)（依存の定義 / DB の移行 / CI の設定 / エージェントの設定 / この道具の設定と実体）

| キー | 中身 |
|---|---|
| `rules` | `{"name": 規則の名前, "paths": [パターン, ...]}` のリスト。空のリストでもよい |
| `max_changed_files` | 変更したファイルの数の上限。0以上の整数 |
| `max_changed_lines` | 足した行と消した行の合計の上限。0以上の整数 |
| `max_binary_files` | バイナリのファイルの数の上限。0以上の整数 |

- 4つのキーはすべて必須にした
  - 上限を書き忘れたときに「上限なし」で通すと、規則を外したのと同じになるため
- 知らないキー、負の数、小数、文字列、`true` は誤りとして終了コード2にする
  - `max_changed_line` のような打ち間違いを、黙って上限なしにしないため
- 例の上限（20ファイル、400行）は書き方を示すための値で、根拠のある数ではない

### パターンの書き方

GitHub の CODEOWNERS と同じく、`.gitignore` の書き方の一部に従う
パスはリポジトリの根からの相対パスで、大文字と小文字を分ける

| 書き方 | 当たるもの | 例 |
|---|---|---|
| スラッシュを含まない | どの深さでも、その名前のファイルかディレクトリ | `AGENTS.md` は `services/api/AGENTS.md` にも当たる |
| 途中か先頭にスラッシュを含む | 根から始まるパス | `db/migrate/` は `services/db/migrate/` に当たらない |
| 末尾のスラッシュ | その名前のディレクトリの下のファイル（同じ名前のファイルには当たらない） | `migrations/` |
| `*` | 区切り（`/`）をまたがない0文字以上 | `requirements*.txt` |
| `?` | 区切りでない1文字 | |
| `**` | 区切りをまたぐ0文字以上（`**/` は0個のディレクトリにも当たる） | `.github/**/*.yml` |

- ディレクトリに当たれば、その下のファイルすべてに当たる（`.claude` は `.claude/agents/x.md` に当たる）
- 次は誤りとして終了コード2にする
  - 書いたとおりに当たらないパターンを、黙って通さないため
  - `!` で始まる否定と、`[ ]` の文字の範囲（CODEOWNERS でも使えない）
  - `\`
  - 前後の空白、空のパターン、`.` と `..` の区切り、`a//b` のような空の区切り

## 数え方

- 比べる範囲は、base と head の merge base から head まで（`git diff base...head` と同じ）
  - PR の画面の差分と同じで、base の側で後から入った変更は数えない
  - merge base が無いとき（浅い clone、つながっていない履歴）は終了コード2にする
- 差分は `git diff-tree -r -z --numstat --find-renames` で取る
  - 利用者の git の設定（`diff.renames` など）で数え方が変わらないように、リネームの検出を明示する
  - `-z` で取り、空白や日本語を含むパスも引用符で囲まれないまま規則に当てる
- リネーム
  - ファイルの数は1件、行の数は中身の変わった分だけを数える
  - 規則には元のパスと先のパスの両方を当てる
  - `migrations/` の外へ動かす変更も回す
- 削除
  - ファイルの数は1件、消した行はすべて行の数に入れる
  - 規則には消したパスを当てる
- バイナリ
  - git が `-` と返し、行の数を測れないファイルは、行の数に入れず、`max_binary_files` で別に数える
  - 例の上限は0にした
  - 行の数で量を測れないので、既定では人に回す
  - 画像を自動で通したいときは、上限を上げる
- 権限だけの変更（`chmod +x`）は、行の数0、ファイルの数1件として数える

## 設定のファイルを守る

設定を書き換えれば規則を外せるので、次の2つを入れた

- 規則は base の側の設定のファイル（`git show <base>:<パス>`）から読む
  - head で規則を消しても、その head を判定する規則は変わらない
  - base に設定のファイルが無いときは終了コード2にする
  - 設定を入れる最初の変更は人が見る
- 設定のファイルのパスは、設定に書かなくても常に人に回す
  - 書き換える / 消す / 動かすのどれでも回す
  - 「この道具の設定（設定から外せない）」という規則の名前で出す

スクリプトそのものは守れない
書き換えたスクリプトを流せば、どんな判定でも返せる
スクリプトは base の側から取り出して流すか、リポジトリの外に置く（下の CI の例）
例の設定では、スクリプトを置く `.github/escalation/` を規則に入れた

## Claude Code から呼ぶ

エージェントにマージを任せる設定で、人に回す変更のマージだけを止める
PreToolUse の hook で、`gh pr merge` を流す前に検査する

[gh-confirm](../gh-confirm/README.md) はマージを毎回利用者に確かめる
こちらは、パスと量の規則に当たったマージだけを止める

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "if": "Bash(gh pr merge *)",
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.github/escalation/escalation_check.py\" --repo \"$CLAUDE_PROJECT_DIR\" --config .github/escalation/config.json --base origin/main --head HEAD 1>&2 || exit 2"
          }
        ]
      }
    ]
  }
}
```

- PreToolUse の hook は、終了コード2でツールの呼び出しを止め、stderr を Claude に渡す
  - 1などほかの終了コードは「止めない誤り」として扱われ、呼び出しは進む
  - そのため `|| exit 2` で、人に回す（1）と判定できない（2）の両方を2にそろえる
- `1>&2` で、当たった規則の一覧も stderr に出し、Claude に渡す
- `if` には許可の規則を1つ書き、`gh pr merge` のときだけ動かす
  - 末尾の ` *` は、引数の無い `gh pr merge` にも当たる
  - `cd x && gh pr merge 12` のようにつないだコマンドは、どれか1つが当たれば動く
  - Claude Code がコマンドを分けられない入力では、規則にかかわらず動く
  - hooks の文書は `if` を best-effort とし、必ず止めたいものは権限の設定で止めるよう書いている
- 手元の `HEAD` を `origin/main` と比べる
  - マージする PR のブランチを checkout し、push した後に使う前提
  - `origin/main` が古いと merge base が古くなり、数える変更が増える

## CI から呼ぶ

GitHub Actions の `pull_request` で判定し、後の工程を出力の `route` で分ける

```yaml
name: escalation-check

on:
  pull_request:

permissions:
  contents: read

jobs:
  route:
    runs-on: ubuntu-latest
    outputs:
      route: ${{ steps.check.outputs.route }}
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - id: check
        shell: bash
        env:
          BASE: origin/${{ github.base_ref }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
        run: |
          git show "$BASE:.github/escalation/escalation_check.py" > "$RUNNER_TEMP/escalation_check.py"
          set +e
          python3 "$RUNNER_TEMP/escalation_check.py" \
            --config .github/escalation/config.json --base "$BASE" --head "$HEAD_SHA" \
            > "$RUNNER_TEMP/result.txt" 2>&1
          code=$?
          set -e
          tee -a "$GITHUB_STEP_SUMMARY" < "$RUNNER_TEMP/result.txt"
          if [ "$code" -eq 0 ]; then route=auto; else route=human; fi
          echo "route=$route" >> "$GITHUB_OUTPUT"
```

- `fetch-depth: 0` で履歴を全部取る
  - 浅い clone では merge base が見つからず、終了コード2になる
- `--head` には PR の head の commit（`github.event.pull_request.head.sha`）を渡す
  - `pull_request` で checkout する既定の commit は、PR を base に合わせた merge の commit
- スクリプトは base の側から取り出して流す
  - PR の側で書き換えたスクリプトで、その PR を判定させないため
  - base にスクリプトが無ければ `git show` が失敗し、`route` が出ないまま止まる
- 自動でマージする工程は、`needs.route.outputs.route == 'auto'` のときだけ動かす

## 試す

```bash
tmp=$(mktemp -d) && cd "$tmp" && git init -q -b main
mkdir -p .github/escalation
cp <このリポジトリ>/tools/escalation-check/config.example.json .github/escalation/config.json
git add -A && git commit -qm base && git switch -qc work
echo 'module example' > go.mod && git add -A && git commit -qm deps
python3 <このリポジトリ>/tools/escalation-check/escalation_check.py \
  --config .github/escalation/config.json --base main --head work
echo "exit=$?"
```

「出力と終了コード」の「人に回すとき」と同じ形の出力が出て、`exit=1` になる

## テスト

```bash
python3 -m unittest discover -s tools/escalation-check
```

テストは、一時のディレクトリに git のリポジトリを作り、実際の commit の差分で確かめる
利用者の git の設定を読まないように `GIT_CONFIG_GLOBAL` と `GIT_CONFIG_NOSYSTEM` を設定し、`diff.renames` は既定と逆の `false` にした
Python 3.9.6と3.15.0、git 2.54.0と2.55.0で通ることを確かめた
README の CI の例の `run` の中身と hook の例の `command` も、手元の bash と sh で流し、人に回す変更で `route=human` と終了コード2、人に回さない変更で終了コード0になることを確かめた（GitHub Actions と Claude Code の上では流していない）

次のように実装を壊すと、テストが落ちることも確かめた
壊すときは、変異ごとに作業用のディレクトリへ写して壊し、このディレクトリの実装は変えていない

| 壊したところ | 落ちたテスト |
|---|---|
| リネームを見つけない | リネームの両方のパスを当てて1件と数える |
| リネームの先のパスだけを規則に当てる | リネームの両方のパスを当てる / 設定のファイルを動かす |
| 行の上限の境界を1つずらす（`>` を `>=`） | 行の上限の境界 / バイナリを行の数に入れない |
| 足した行だけを数える | 行の上限の境界 / 消した行を数える |
| merge base ではなく base から比べる | merge base から数える |
| 設定を head から読む | 規則は base から読む / 設定のファイルを回す / 判定できないときの一部 |
| 設定のファイルを守る規則を足さない | 規則は base から読む / 設定のファイルを回す |
| `-z` を付けない | 空白と日本語のパス / リネーム / 規則と当たったファイル ほか |
| バイナリの上限を見ない | バイナリを別の上限で数える |
| 判定できないときに0を返す | 判定できないときは終了コード2 |
| `*` が区切りをまたぐ | パターンの当たり方 |
| 親のディレクトリに当てない | パターンの当たり方 / 例の設定 / 規則と当たったファイル ほか |
| スラッシュの無いパターンを根に固定する | パターンの当たり方 / 例の設定 |
| 上限に `true` を受け付ける | 規則を緩める設定を誤りにする |
| 設定の知らないキーを受け付ける | 規則を緩める設定を誤りにする |
| 当たったファイルの一覧を切らない | 長い一覧を切る |

`rev-parse` から `--end-of-options` を外しても、テストは落ちない
ref の後ろに `^{commit}` を付けて渡すので、オプションに見える ref もオプションとして読まれないため
外しても挙動は変わらないが、ref をオプションとして読ませない意図を示すために残した

## 限界

- パスと量しか見ない
  - 規則に当たらない場所の危ない変更は止めない
- スクリプトとワークフローの定義を書き換える変更は、この道具だけでは止められない
  - CODEOWNERS とブランチの保護で、`.github/` などの変更に所有者の承認を必須にすると、GitHub の側で止められる
- `.gitattributes` で `-diff` にしたファイルは、git がバイナリとして返すので、行の数ではなくバイナリの数で数える
- 大文字と小文字を分けて当てる
  - 大文字と小文字を区別しないファイルシステムで、`agents.md` のように別の書き方で作ったファイルには当たらない
- リネームの検出は git の既定（中身が50%以上同じ）に従う
  - 検出されないリネームは、削除と追加の2件として数える
- hook の例は、マージする PR ではなく手元の `HEAD` を比べる
  - 別の PR の番号を渡したマージには合わない
- hook の例の `if` は、`gh pr merge` の形にだけ当たる
  - `gh api` で merge の API を呼ぶマージは止めない（[gh-confirm](../gh-confirm/README.md) は `gh api` と `bash -c` で包んだ形も読む）
- Windows では動かしていない

## 確かめていないこと

- 実際の Claude Code のセッションで、hook がマージを止めること
  - 終了コードと `if` の当たり方は、公式の文書に合わせた
- 実際の GitHub Actions で、CI の例が動くこと
- `pull_request` で流れるワークフローの定義が、PR の側の変更を含むか
  - 公式の文書のイベントのページでは確かめられなかった
- merge queue の `merge_group` のイベントで呼ぶときに、base と head に何を渡すか

## 参照資料

- [Claude Code の hooks](https://code.claude.com/docs/en/hooks)（PreToolUse の終了コード2、`if`、`CLAUDE_PROJECT_DIR`）
- [Claude Code の permissions](https://code.claude.com/docs/en/permissions)（末尾の ` *` が引数の無いコマンドにも当たること、つないだコマンドの扱い）
- [GitHub Actions のイベント](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)（`pull_request` の `GITHUB_SHA` と `github.event.pull_request.head.sha`）
- [CODEOWNERS](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)（パターンの書き方と、所有者の承認を必須にするブランチの保護）

## 出典

「人に回す変更を、判断ではなくパスの規則で決める」という考え方は、次の投稿による

- X の投稿、Akshay Pachaar、2026-12-06 https://x.com/akshay_pachaar/status/2129640314420052121
