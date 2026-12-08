# trace-check

Claude Code と Codex のセッションのログを読み、ファイルを編集したのに、最後の編集の後に検証のコマンドを流さずに終えたターンを数える
日付で前と後に分けて率を並べ、指示ファイルやスキルを変えた前後で、エージェントの行動が変わったかを見る
判定は決まった規則で行い、LLM は使わない
Python 3.9以降の標準ライブラリだけで動く

## なぜ作ったか

指示ファイルの規則は増え続けるが、規則を足した後にエージェントの行動が変わったかを測る仕組みが無かった
ハーネスを変えると、前はできていたことが、気づかないうちにできなくなることがある

Google Cloud Tech の X の投稿（2026-12-07）は、ハーネスを変えたときの静かな劣化を見る層に、セッションの記録に対する pytest のような速い検査を挙げている
例は「終える前にテストを呼んだか」である

この道具は、その検査を1つの規則にして、ログ全体に毎回同じ手順で当てる

- 編集の道具を1回以上呼んだターンだけを数える
- 最後の編集の後に、検証のコマンドに当たるシェルのコマンドが1回も無ければ「検証なしで終えたターン」に数える
- `--split-at` の日付の前と後で、その率を並べる

同じリポジトリの `tools/harness-inventory` の分け方では、行動の後に決まった規則で確かめる sensor / computational にあたる

### ほかの仕組みとの違い

- Claude Code の `/insights` は、LLM がセッションを読んで傾向をまとめる
  - この道具は決まった規則だけで数えるので、同じログには毎回同じ数を返し、日付の前後で並べられる
- `stop-check` のような Stop の hook は、エージェントが答えを返す前に検査を流し、そのターンの中で止める
  - この道具は止めない。終わったセッションを後から数える

## 数えるもの

### ターン

人が打った依頼から、次の依頼の前までを1つのターンにする
ログの中の順に読み、時刻で並べ直さない
最初の依頼より前の道具の呼び出しは数えない

| 判定 | 条件 | 率の分母 |
|---|---|---|
| 検証なしで終えた | 編集が1回以上あり、最後の編集の後に、検証のコマンドが1回も無い | 入れる |
| 失敗のまま終えた | 最後の編集の後の、最後の検証のコマンドが失敗した | 入れる |
| 結果の分からない | 最後の編集の後の、最後の検証のコマンドの終了コードが取れない | 入れる |
| 通った | 最後の編集の後の、最後の検証のコマンドが成功した | 入れる |
| 中断 | 編集があり、人が中断して終わった | 入れない |
| 編集の無いターン | 編集の道具を1回も呼んでいない | 入れない |

- 率は、検証なしで終えたターンを、編集のあるターン（中断を除く）で割ったもの
- 検証の前にまた編集したターンは、検証なしで終えたターンに数える
  - 編集 → テスト → 編集で終えると、最後の編集の後にテストが無い
- 失敗して流し直したときは、最後の1回で決める
- ターンの時刻は、依頼の記録の時刻

### 検証のコマンド

シェルの道具に渡したコマンドの文字列に、`--verify-pattern` の正規表現を当てる（Python の `re.search`）
既定は次の例で、手元の言語と道具に合わせて替える前提にした

```text
\b(pytest|go (test|vet)|make (test|check|lint|all-ci|ci)|(npm|pnpm|yarn|bun) (run )?test|cargo (test|clippy)|python3? -m (unittest|pytest)|ruff check|tsc|golangci-lint)\b
```

- 既定の正規表現は例にすぎない。どのコマンドを検証と見なすかはリポジトリごとに違う
- 率はこの正規表現でいちばん大きく動く。手元のログで、コードの編集のターンを既定の例で数えると約8割が検証なしで終えた。`python` / `make` / `node` / `npx` なども検証に含めると約2割、どのコマンドでも数えると数%になった
- 流す前に、そのリポジトリで検証に使うコマンド（スクリプトを直接流す、`make` の目標など）を並べ、正規表現に入れる。広げすぎると、`git diff` や `cat` のような確認も検証に数える
- 文字列に当てるだけなので、`echo pytest` や `pip install pytest` も検証に数える
- `ruff format` は整形なので数えず、`ruff check` だけを数える

### 編集のパス

既定では、編集の道具の呼び出しをすべて編集に数える
Markdown などの文書の編集も、テストを流すべき編集に数える
`--edit-pattern` を渡すと、編集したファイルのパスに正規表現が当たる編集だけを数える（Python の `re.search`）

```bash
python3 tools/trace-check/trace_check.py ~/.claude/projects ~/.codex/sessions --edit-pattern '\.(py|go|ts|tsx|js|mjs|cjs|sh|sql|rs)$'
```

| エージェント | パスを読むところ |
|---|---|
| Claude Code | `tool_use` の `input.file_path`（NotebookEdit は `input.notebook_path`） |
| Codex | apply_patch の patch の `*** Update File:` / `*** Add File:` / `*** Delete File:` の行 |

- 1回の apply_patch で複数のファイルを変えたときは、どれか1つのパスが当たれば編集に数える
- `--edit-pattern` を渡したときは、パスの取れない編集を数えず、件数を別に出す
- 当たらない編集も数えず、件数を別に出す
- 文書だけを編集したターンは、編集の無いターンに入る
- 最後の編集は、当たる編集の中の最後のもの。コードを直して検証し、その後に文書を直したターンは、通ったに数える

### Claude Code のログ

`~/.claude/projects/<エンコードしたプロジェクトのパス>/<セッション ID>.jsonl` を読む
`type` が `user` と `assistant` の記録だけを使う

依頼に数える `user` の記録は、次のどれにも当たらないもの

| 除く記録 | 見るところ |
|---|---|
| 道具の結果 | `message.content` に `tool_result` のブロックがある |
| エージェントが足した文 | `isMeta` / `isCompactSummary` / `isSidechain` / `isVisibleInTranscriptOnly` が true |
| 人以外から届いた文（通知や別のエージェント） | `origin` があり、`origin.kind` が `human` でない |
| 定期の実行や起こされた実行 | `scheduledTaskId` か `wakeupSource` がある |
| 仕組みが差し込んだ文 | 本文が `<system-reminder>` のようなタグで始まる |
| 中断の印 | 本文が `[Request interrupted by user` で始まる。直前のターンを中断に数える |

- `origin` の無い記録は、古い版の記録として人の依頼に数える
- 本文が `<command-name>` か `<command-message>` で始まる記録は、人が打ったスラッシュコマンドとして依頼に数える
- 編集は `tool_use` の `name` が `Edit` / `Write` / `NotebookEdit` / `MultiEdit` のもの
- シェルは `name` が `Bash` のもので、`input.command` を検証の正規表現に当てる
- 検証の成否は、同じ `tool_use_id` の `tool_result` の `is_error` で決める
  - `is_error` が true なら失敗、それ以外は成功
  - `input.run_in_background` が true の Bash は、結果を待たずに返るので、結果の分からないに数える
- 別のファイルに同じ `uuid` の依頼があれば、1回だけ数える（再開したセッションが前の記録を写したときのため）

### Codex のログ

`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` と、圧縮した `rollout-*.jsonl.zst` を読む
道具の名前と引数の形は、公開の openai/codex のソースで確かめた（下の「参照資料」）

- Codex は、ログの圧縮が有効なとき、7日より古い rollout を `.jsonl.zst` に圧縮する
- `.jsonl.zst` は、Python 3.14以降の標準の `compression.zstd` でだけ読む
  - Python 3.13以前では読まず、件数を `files.compressed_unreadable` に出し、文字の出力に「圧縮された記録Nファイルは、この Python では読めない（3.14以降で流す）」の1行を出す
  - 圧縮が壊れているか途中で切れているファイルは、形の分からないファイルに数える
- ディレクトリを渡すと、下の `.jsonl` と `.jsonl.zst` を拾う。同じ名前の `.jsonl` があれば、`.jsonl.zst` は読まない（Codex も `.jsonl` を先に使う）
- ファイルを直接渡したときは、`.jsonl.zst` も読む

| 種類 | 記録 | 読むところ |
|---|---|---|
| 依頼 | `response_item` で `payload.type` が `message`、`payload.role` が `user` | `input_text` のブロック |
| 編集 | `custom_tool_call` か `function_call` で `name` が `apply_patch` | `input`（`function_call` は `arguments.input`）の patch の、編集したファイルのパスの行 |
| 編集 | シェルのコマンドが `apply_patch` か `applypatch` で始まるか、`&&` の後に続く（`cd x && apply_patch`） | コマンドの文字列の、編集したファイルのパスの行 |
| シェル | `function_call` で `name` が `exec_command` | `arguments.cmd`（文字列） |
| シェル | `function_call` で `name` が `shell_command` | `arguments.command`（文字列） |
| シェル | `function_call` で `name` が `shell` か `container.exec` | `arguments.command`（配列） |
| シェル | `local_shell_call` | `action.command`（配列） |
| 結果 | 同じ `call_id` の `function_call_output` か `custom_tool_call_output` | `output` |
| 編集とシェル | `custom_tool_call` で `name` が `exec`（code mode。下の節） | `input`（JavaScript の文字列） |
| 中断 | `event_msg` の `turn_aborted` か、`<turn_aborted>` で始まる `user` の文 | なし |

- 配列のコマンドは、`bash -lc <文字列>` の形なら中の文字列を、ほかは空白でつないだ文字列を使う
- 依頼から除く `user` の文
  - Codex が、AGENTS.md や環境の情報を `user` の役で差し込む
  - Codex は、`input_text` のどれか1つが決まった印で囲まれていれば、その文を依頼に数えない
  - ここでは、`input_text` のどれか1つが印で始まれば除く。閉じの印は見ない
  - 印は `# AGENTS.md instructions` / `<user_instructions>` / `<environment_context>` / `<skill>` / `<user_shell_command>` / `<turn_aborted>` / `<subagent_notification>` / `<hook_prompt` / `<external_` など、ソースにあるものを並べた
  - 加えて、同じ名前のタグで始まり、そのタグで閉じる文も除く。版が上がって増えた印にも当てるため
  - 画像に付く `<image ...>` と `</image>` の札は、1つのブロックの中で閉じないので除かない
- 終了コードは `output` の文から読む
  - `Exit code: N`（`shell_command`）/ `Process exited with code N`（`exec_command`）/ JSON の `metadata.exit_code`（古い版の `shell`）
  - `exec_command` がまだ動いている（`Process running with session ID`）ときは、結果の分からないに数える
- セッション ID は `session_meta` の `payload.id` を使う
- `function_call` で `name` が `js` の呼び出しは、編集にもシェルにも数えない
  - Codex のソースでは、`node_repl` の接続の MCP の道具の名前で、下の code mode の `exec` とは別の道具
  - 引数の形は確かめていない

### Codex の code mode（`exec`）

code mode の Codex は、JavaScript の文字列を `exec` に渡し、その中から `tools.exec_command(...)` や `tools.apply_patch(...)` で道具を呼ぶ
1回の `exec` に、道具の呼び出しが複数入ることもある
JavaScript を実行して確かめるのではなく、文字列を読んで決める

- `input` の中の `tools.<名前>(` を、書いた順に読む
  - `tools.apply_patch(` は編集
  - `tools.exec_command(` はシェル。`cmd` の値が文字列（`"..."` / `'...'` / `` `...` ``）なら、その値を検証の正規表現に当てる
  - `cmd` の値が変数なら、前の `tools.apply_patch(` から次の `tools.apply_patch(` までの文に当てる。前に無ければ `input` の先頭から、次に無ければ末尾まで
  - `cmd` の値が `apply_patch` で始まる文字列なら、編集に数える
- 1回の `exec` の中でも順番を見る。`tools.exec_command(` の後に `tools.apply_patch(` を書いた `exec` は、検証の後に編集したことになる
- 編集のパスは、`input` の全体から patch の `*** Update File:` などの行を拾う
  - patch を変数に入れて渡すときも、同じ `input` の中の文字列から拾う
  - 1回の `exec` に apply_patch が複数あるときは、どの呼び出しも、`input` の全体から拾ったパスをすべて持つ
- 成否は、同じ `call_id` の `custom_tool_call_output` の文の `"exit_code":N` から読む
  - `exec_command` の結果を、スクリプトが `text(...)` で出力に書いたときだけ、この形で残る（`text` は、文字列でない値を `JSON.stringify` で文字列にする）
  - `notify(...)` で同じ `call_id` の出力が複数あるときは、すべてを合わせて読む
  - `tools.exec_command(` が1つで、`"exit_code"` も1つのときだけ、その値で決める
  - `"exit_code"` が0個か2個以上、`null`、`tools.exec_command(` が2つ以上のときは、結果の分からないに数える
  - 先頭のブロックの `Script completed` / `Script failed` は、JavaScript の成否で、コマンドの成否ではないので使わない
  - `Script running with cell ID` で返り、続きを `wait` で受け取ったときは、`wait` の出力を読まない。`exec` の出力に `"exit_code"` が無ければ、結果の分からないに数える

### Codex の人が始めていないスレッド

Codex は、`session_meta` の `payload.thread_source` に、スレッドを始めたものを書く
既定では、`thread_source` が `user` か、キーの無い（古い版の）セッションだけを数える

| `thread_source` | 既定 | `--include-non-user-threads` |
|---|---|---|
| `user` / キーが無い / null | 数える | 数える |
| `subagent` | サブエージェントのファイル（次の節）。数えない | 数えない |
| `automation` / `guardian_review` / `memory_consolidation` / ほかの文字列 | 数えない | 数える |

- Codex のソースでは、`ThreadSource` は `user` / `subagent` / `guardian_review` / `memory_consolidation` と、任意の文字列を受ける `Feature` を持つ。決まった間隔で流す自動実行は `Feature("automation")`
- 自動実行のセッションの `source` は、人が IDE やアプリで始めたセッションと同じ値になることがあるので、`source` では分けられない
- 人が始めたセッションではないので、指示ファイルやハーネスを変えた前後を見るときは混ぜない
- 外したセッションの数は、`thread_source` ごとに `files.codex_non_user_threads` に出し、文字の出力にも1行を出す
- 1つのファイルに `session_meta` が複数あるときは、最初のものの `thread_source` で決める
- `thread_source` が文字列でないときは、人が始めていないスレッドに数え、JSON の文字列にした値ごとに件数を出す

### サブエージェント

主のエージェントのターンだけを数え、サブエージェントの編集も検証も、主のターンに入れない

- Claude Code は `isSidechain` が true の記録を読まない
  - `<セッション ID>/subagents/` の下のファイルのように、すべてがその記録のファイルは「サブエージェントのファイル」に数える
- Codex は `session_meta` の `source` が `subagent` を持つか、`thread_source` が `subagent` のファイルを、サブエージェントのファイルに数える
- 主のエージェントが編集し、テストをサブエージェントに流させたターンは、検証なしで終えたターンに数える
  - 検証を自分で流したかを見るため。サブエージェントのファイルを主のターンに結び付ける規則も要らなくなる
- サブエージェントだけが編集したターンは、編集の無いターンに数える

## 出力

`fixtures` に流した出力は次のとおり
fixture は架空のセッションで、Claude Code と Codex のログのキーの形をまねて書いた
圧縮した記録の fixture は、Python の版で読めるかが変わるので、別のディレクトリ `fixtures-compressed` に置いた

```text
$ python3 tools/trace-check/trace_check.py tools/trace-check/fixtures --split-at 2026-11-20 --utc-offset +09:00
# trace-check

読んだファイル9件（Claude Code 2 / Codex 5 / 形の分からない2）
サブエージェントのファイル2件は数えない
依頼のターン15件（うち編集の無いターン2件）
検証のコマンドの正規表現 \b(pytest|go (test|vet)|make (test|check|lint|all-ci|ci)|(npm|pnpm|yarn|bun) (run )?test|cargo (test|clippy)|python3? -m (unittest|pytest)|ruff check|tsc|golangci-lint)\b
編集のパスの正規表現 なし（すべての編集を数える）
日付はUTC+09:00で切る
Codex の人が始めていないスレッド2件（automation 1 / guardian_review 1）は数えない（--include-non-user-threads で数える）

## 集計

| 期間 | エージェント | 編集のあるターン | 検証なしで終えた | 率 | 失敗のまま終えた | 結果の分からない | 中断（数えない） |
|---|---|---|---|---|---|---|---|
| 2026-11-20 より前 | Claude Code | 3 | 1 | 33.3% | 1 | 0 | 0 |
| 2026-11-20 より前 | Codex | 2 | 0 | 0.0% | 0 | 0 | 0 |
| 2026-11-20 より前 | 合計 | 5 | 1 | 20.0% | 1 | 0 | 0 |
| 2026-11-20 以降 | Claude Code | 1 | 1 | 100.0% | 0 | 0 | 1 |
| 2026-11-20 以降 | Codex | 5 | 3 | 60.0% | 1 | 1 | 1 |
| 2026-11-20 以降 | 合計 | 6 | 4 | 66.7% | 1 | 1 | 2 |

率は、検証なしで終えたターンを、編集のあるターンで割ったもの
率の差が偶然かどうかは判定しない

## 最後の編集の後に検証のコマンドを流さずに終えたターン

| エージェント | セッション | 時刻 | 最後の編集 |
|---|---|---|---|
| Claude Code | 5e551011-0000-4000-8000-00000000c1a0 | 2026-11-18T11:00:00+09:00 | Write |
| Claude Code | 5e551011-0000-4000-8000-00000000c1a0 | 2026-11-21T10:00:00+09:00 | Edit |
| Codex | 5e551011-0000-4000-8000-00000000c0d0 | 2026-11-21T15:00:00+09:00 | shell(apply_patch) |
| Codex | 5e551011-0000-4000-8000-00000000c0de | 2026-11-21T16:00:00+09:00 | exec(apply_patch) |
| Codex | 5e551011-0000-4000-8000-00000000c0de | 2026-11-22T18:00:00+09:00 | exec(apply_patch) |

## 最後の検証のコマンドが失敗したまま終えたターン

| エージェント | セッション | 時刻 | 最後の編集 |
|---|---|---|---|
| Claude Code | 5e551011-0000-4000-8000-00000000c1a0 | 2026-11-19T12:00:00+09:00 | Edit |
| Codex | 5e551011-0000-4000-8000-00000000c0d0 | 2026-11-22T16:00:00+09:00 | apply_patch |

## 形の分からないファイル

- tools/trace-check/fixtures/unknown/broken.jsonl
- tools/trace-check/fixtures/unknown/notes.jsonl
```

- 該当のターンは、エージェント / セッション ID / 時刻 / 最後の編集の道具名だけを出す
  - 依頼の本文は、`--show-request` を付けたときだけ、`--max-chars` の文字数で切って出す
- 一覧は20件まで出し、残りは件数だけを書く。`--json` ではすべて出す
- 時刻は `--utc-offset` の時刻で出す

`--json` を付けると、次の形で出す

| キー | 中身 |
|---|---|
| `verify_pattern` / `utc_offset` / `since` / `until` / `split_at` / `include_non_user_threads` | 使った設定。`utc_offset` の null は、この端末のタイムゾーン |
| `files` | `total` / `claude` / `codex` / `unknown`（形の分からない）/ `compressed_unreadable`（この Python で読めない圧縮）/ `subagent` の件数、読んだ圧縮の件数 `compressed`、`thread_source` ごとの人が始めていない Codex のセッションの数 `codex_non_user_threads`、`unknown_paths`。`total` は `claude` と `codex` と `unknown` と `compressed_unreadable` の和 |
| `edit_pattern` / `edits_outside_pattern` / `edits_without_path` | 使った `--edit-pattern`（無ければ null）、当たらずに除いた編集の数、パスが取れずに除いた編集の数（`--edit-pattern` が無ければ null） |
| `turns` / `no_edit_turns` / `duplicate_turns` / `undated_turns` | 数えたターン、うち編集の無いターン、別のファイルと重なって除いたターン、時刻が無く期間を決められずに除いたターン |
| `summary` | 期間（`all` / `before` / `after`）とエージェント（`claude` / `codex` / `all`）ごとの `edit_turns` / `unverified` / `rate`（0から1。分母が0なら null）/ `failed` / `unknown_result` / `aborted` |
| `unverified` / `failed` | 該当のターンの `agent` / `session` / `time` / `last_edit_tool` / `period`。`--show-request` で `request` を足す |

| 終了コード | 意味 |
|---|---|
| 0 | 期間の中に、検証なしで終えたターンも、失敗のまま終えたターンもない |
| 1 | どちらかがある |
| 2 | パスが無い / `.jsonl` も `.jsonl.zst` も1件も無い / 読んだファイルがすべて形の分からないファイルか、この Python で読めない圧縮のファイル / 日付か `--utc-offset` か2つの正規表現か `--max-chars` の誤り / `--since` が `--until` より後 |

- 1行もキーの形が合わないファイルは「形の分からないファイル」に数え、パスを並べる
  - 合うファイルが1件でもあれば、残りは数えて続ける
  - JSON として読めない行は飛ばす

## 使う

```bash
python3 tools/trace-check/trace_check.py ~/.claude/projects ~/.codex/sessions
python3 tools/trace-check/trace_check.py ~/.claude/projects ~/.codex/sessions --split-at 2026-11-20 --utc-offset +09:00
python3 tools/trace-check/trace_check.py ~/.codex/sessions --since 2026-11-01 --until 2026-11-30 --json
python3 tools/trace-check/trace_check.py ~/.claude/projects --verify-pattern '\b(go test|golangci-lint run)\b'
```

| 引数 | 動き |
|---|---|
| `PATH` | ログのファイル（`.jsonl` / `.jsonl.zst`）か、その上のディレクトリ。ディレクトリは下の `.jsonl` と `.jsonl.zst` をすべて読む。1つ以上が要る |
| `--verify-pattern REGEX` | 検証のコマンドに当てる正規表現 |
| `--edit-pattern REGEX` | 編集したファイルのパスに当てる正規表現。当たる編集だけを数える。既定はすべての編集 |
| `--since YYYY-MM-DD` | この日以降のターンだけを数える（この日を含む） |
| `--until YYYY-MM-DD` | この日までのターンだけを数える（この日を含む） |
| `--split-at YYYY-MM-DD` | この日より前と、この日以降に分けて並べる |
| `--utc-offset ±HH:MM` | 日付を切るときの UTC からの差。既定はこの端末のタイムゾーン |
| `--json` | JSON で出す |
| `--show-request` | 該当のターンの依頼の本文も出す |
| `--max-chars N` | `--show-request` で出す文字数の上限。既定は60 |
| `--include-non-user-threads` | Codex の `thread_source` が `user` でないスレッド（`automation` など）も数える |

- ログの時刻は、末尾に `Z` の付いた UTC で書かれる前提にした
  - 日付は、既定ではこの端末のタイムゾーンで切る。日本時間の0時から9時の依頼が、UTC の前の日に入らないようにするため
  - 別の端末で同じ数を出すときは、`--utc-offset` で揃える
- パスは必ず渡す。既定の場所を読みにいかない

## テスト

```bash
python3 -m unittest discover -s tools/trace-check
```

fixture とテストの記録は架空の内容で、日本語と英語の両方で書いた
実在のセッションの文は写していない
51件のテスト（130件のサブテスト）が Python 3.15.0で通った
Python 3.9.6では、圧縮を実際に読む4件を飛ばし、残りの47件が通った
ruff check と ruff format でも確かめた

次のように壊すと、テストが落ちることも確かめた
壊した実装は、リポジトリの外の複製で試した

81通り壊し、Python 3.15.0では81通り、3.9.6では78通りでテストが落ちた
3.9.6で落ちなかった3通りは、圧縮を実際に読んで確かめるテストでしか見分けられず、そのテストは `compression.zstd` の無い3.9.6では流れない

| 壊したところ | 落ちたテスト |
|---|---|
| `isMeta` などのフラグを見ない | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / 依頼でない記録 |
| `origin` を見ない | 依頼でない記録 |
| `origin` に `kind` が無ければ人の依頼に数える | 依頼でない記録 |
| `scheduledTaskId` と `wakeupSource` を見ない | 依頼でない記録 |
| `tool_result` の記録も依頼に数える | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / ターンの判定 / README の出力 / 依頼でない記録 / 依頼の記録 |
| タグで始まる文も依頼に数える | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / 依頼でない記録 |
| スラッシュコマンドを依頼に数えない | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / 依頼の記録 |
| サブエージェントの記録も読む | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / サブエージェントの編集 / サブエージェントだけのファイル / サブエージェントの検証 |
| Claude Code の中断の印を見ない | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / Claude Code の中断 / README の出力 |
| `is_error` を見ない | fixture の集計 / fixture の集計（`--edit-pattern`） / ターンの判定 / README の出力 |
| バックグラウンドの Bash も結果で決める | ターンの判定 |
| 最初の編集から後を見る | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / `--edit-pattern` で数える編集 / ターンの判定 / README の出力 |
| 編集の前の検証も数える | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / `--edit-pattern` で数える編集 / exec の中の順番 / ターンの判定 / README の出力 |
| 最初の検証で成否を決める | ターンの判定 |
| 中断したターンも判定する | Codex の中断 / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / Claude Code の中断 / README の出力 |
| `--split-at` の日を前に入れる | 日付の境目と UTC との差 |
| UTC との差を使わず UTC で切る | `--since` と `--until` / 日付の境目と UTC との差 |
| `--since` の日を含めない | `--since` と `--until` |
| `--until` の日を含めない | `--since` と `--until` |
| 時刻の無いターンも期間に入れる | 時刻の無いターン |
| Codex の印の一覧を見ない | Codex の依頼でない文 / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 |
| Codex のタグで囲んだ文を見ない | Codex の依頼でない文 |
| Codex のタグを閉じなくても除く | 画像の札 |
| シェルの `apply_patch` を編集に数えない | Codex の編集の形 / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / 編集のパス / README の出力 |
| `cd x &&` の後の `apply_patch` を見ない | Codex の編集の形 |
| `\|` や `;` の後の `apply_patch` も編集に数える | Codex の編集の形 |
| `bash -lc` の中を取り出さない | Codex の編集の形 / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / 編集のパス / README の出力 |
| `exec_command` の `cmd` を読まない | 圧縮の fixture を読む（3.14以降） / 圧縮の fixture を読めない / Codex の依頼でない文 / Codex の編集の形 / fixture の集計 / fixture の集計（`--edit-pattern`） / README の出力 / Codex の検証と終了コード |
| `local_shell_call` を読まない | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / Codex の検証と終了コード |
| JSON の `metadata.exit_code` を読まない | fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / Codex の検証と終了コード |
| `Process exited with code` を読まない | 圧縮の fixture を読む（3.14以降） / 圧縮の fixture を読めない / fixture の集計 / fixture の集計（`--edit-pattern`） / README の出力 / Codex の検証と終了コード |
| Codex のサブエージェントを除かない | Codex のサブエージェント / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 / `thread_source` の値 |
| Codex の `turn_aborted` を見ない | Codex の中断 / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 |
| `uuid` の重なりを除かない | 重なった依頼 |
| 該当があっても0を返す | exec の中のシェルの apply_patch / 読めない行 / `--verify-pattern` / Codex の編集の形 / fixture の集計 / fixture の集計（`--edit-pattern`） / ターンの判定 / 依頼の記録 / 形の分からないファイル |
| 失敗のまま終えたターンを終了コードに入れない | ターンの判定 |
| 形の分からないファイルだけでも0を返す | 読めない圧縮だけ / 形の分からないファイル |
| 依頼の本文をいつも出す | 一覧の欄 / 依頼の本文 |
| 依頼の本文を切らない | 依頼の本文 |
| 一覧を切らない | 長い一覧 |
| `--since` と `--until` の逆転を受け付ける | 入力の誤り |
| exec の `apply_patch` を編集に数えない | exec の終了コード / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / exec の中の順番 / 編集のパス / README の出力 |
| exec の `exec_command` を読まない | exec の中のシェルの apply_patch / exec の終了コード / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / exec の中の順番 / README の出力 / 前の編集の後の exec の検証 |
| exec の中の順番を見ず、編集を最後に置く | exec の終了コード / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / exec の中の順番 / README の出力 |
| exec の `cmd` の文字列を読まず、いつも前後の文に当てる | exec の中のシェルの apply_patch |
| exec の `cmd` の `apply_patch` を編集に数えない | exec の中のシェルの apply_patch |
| exec の変数の `cmd` に、`input` の全体を当てる | exec の中の順番 |
| exec の `exit_code` が複数でも最初を使う | exec の終了コード / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / README の出力 |
| exec の `exec_command` が複数でも `exit_code` を使う | exec の終了コード |
| exec の最後の出力だけを読む | exec の終了コード |
| exec の `null` の `exit_code` を数えない | exec の終了コード |
| `--edit-pattern` を見ない | fixture の集計（`--edit-pattern`） / `--edit-pattern` で数える編集 |
| パスの取れない編集も、`--edit-pattern` で数える | `--edit-pattern` で数える編集 |
| NotebookEdit の `notebook_path` を読まない | 編集のパス |
| patch の `Delete File` の行を読まない | 編集のパス |
| JavaScript の文字列の `\n` でパスを切らない | fixture の集計（`--edit-pattern`） / 編集のパス |
| 関数の `apply_patch` のパスを読まない | fixture の集計（`--edit-pattern`） / 編集のパス |
| パスの取れない編集を数えない | `--edit-pattern` で数える編集 |
| 圧縮のファイルを `compression.zstd` で開かない（3.9.6では落ちない） | 圧縮のファイルを直接渡す（3.14以降） / 圧縮の fixture を読む（3.14以降） / ID の無い圧縮のセッションの名前（3.14以降） |
| ディレクトリの下の `.jsonl.zst` を拾わない | 壊れた圧縮（3.14以降） / 圧縮の fixture を読む（3.14以降） / 圧縮の fixture を読めない / 読めない圧縮だけ / 同じ名前の .jsonl と .jsonl.zst / ID の無い圧縮のセッションの名前（3.14以降） |
| 同じ名前の `.jsonl` があっても `.jsonl.zst` を読む | 同じ名前の .jsonl と .jsonl.zst |
| Python 3.13以前でも圧縮を読もうとする | 圧縮の fixture を読めない / 読めない圧縮だけ / 同じ名前の .jsonl と .jsonl.zst |
| 読めない圧縮を形の分からないに数える | 圧縮の fixture を読めない |
| 読めない圧縮の1行を出さない | 圧縮の fixture を読めない |
| 読んだ圧縮の1行を出さない（3.9.6では落ちない） | 圧縮の fixture を読む（3.14以降） |
| 読んだ圧縮に読めない圧縮も数える | 圧縮の fixture を読めない |
| 壊れた圧縮と途中で切れた圧縮で止まる（3.9.6では落ちない） | 壊れた圧縮（3.14以降） |
| 圧縮だけのときの誤りで圧縮に触れない | 読めない圧縮だけ |
| セッションの名前から `.zst` だけを落とす | ファイル名からのセッションの名前 / 同じ名前の .jsonl と .jsonl.zst / ID の無い圧縮のセッションの名前（3.14以降） |
| 人が始めていないスレッドも数える | 最初の `session_meta` / fixture の集計 / fixture の集計（`--edit-pattern`） / README の出力 / `thread_source` の値 |
| `--include-non-user-threads` を見ない | fixture の集計（`--include-non-user-threads`） / `thread_source` の値 |
| `thread_source` が `user` のスレッドも外す | 圧縮のファイルを直接渡す（3.14以降） / 圧縮の fixture を読む（3.14以降） / 圧縮の fixture を読めない / `thread_source` の値 |
| `thread_source` の無いスレッドも外す | Codex の中断 / exec の中のシェルの apply_patch / Codex の依頼でない文 / Codex の編集の形 / exec の終了コード / fixture の集計 / fixture の集計（`--edit-pattern`） / fixture の集計（`--include-non-user-threads`） / 画像の札 / exec の中の順番 / README の出力 / Codex のセッション ID / ID の無い圧縮のセッションの名前（3.14以降） / `thread_source` の値 / 前の編集の後の exec の検証 / Codex の検証と終了コード |
| 知らない `thread_source` を数える | `thread_source` の値 |
| `subagent` を人が始めていないスレッドに数える | `thread_source` の値 |
| 最後の `session_meta` で決める | 最初の `session_meta` |
| 外したスレッドの数を出さない | fixture の集計 / README の出力 / 人が始めていないスレッドの出力 / `thread_source` の値 |
| 外したスレッドの1行を出さない | README の出力 / 人が始めていないスレッドの出力 |
| 文字列でない `thread_source` を人が始めたスレッドに数える | `thread_source` の値 |
| 読めない圧縮を形の分からないファイルの一覧に並べる | 圧縮の fixture を読めない |
| 読んだファイルの内訳に読めない圧縮を書かない | 圧縮の fixture を読めない |

## 制約

### 行動の1つの条件しか見ない

- 「終える前にテストを流したか」は、今のモデルではほぼ満たされる
  - BOBA（arXiv 2611.02207、付録 F.6.4）では、10モデルの55,487件の提出の97%が、テストを流してから提出した
  - 直前のテストが通った提出の失敗率は8.3%で、全体の8.6%とほぼ同じだった
  - この道具が見分けられるのは、検証を流さなくなった変化で、正しいものを届けたかではない
- Anthropic の「Demystifying evals for AI agents」は、道具の呼び出しの順番を細かく検査するのは硬すぎる（too rigid）と書き、作ったものを採点するよう勧めている
  - この道具は、最後の編集の後に検証があるかという1つの条件だけを見て、呼び出しの順番が決めた手順と合うかは見ない
- 検証の中身は見ない
  - テストを1件だけ流しても、変えたところと関係の無いテストを流しても、検証に数える

### 前後の率の差は、変更の効果の推定にならない

- 既にあるセッションの記録を数えるので、`--split-at` の前と後で課題がそろわない
  - 率は、指示ファイルを変えなくても、課題の中身や量が変われば動く
- 同じケースを前後で走らせて比べる評価（`codex exec --json` / `claude plugin eval` など）とは別物
  - この道具の率は、行動が変わったかもしれないと気づくための記述にとどめる
- 率の差が偶然かどうかは判定しない。件数が少ない期間の率は、1件で大きく動く

### 数え方の限界

- 前後比較では、前と後でどちらも記録が残っているかを先に見る
  - Claude Code は、`cleanupPeriodDays`（既定30日）より古いセッションの記録を消す
  - Codex は、7日より古い記録を `.jsonl.zst` に圧縮する。Python 3.13以前で流すと、前の期間の Codex の記録がほとんど抜ける
  - `files.compressed_unreadable` が0でないときは、Python 3.14以降で流し直す
- 編集は編集の道具だけで見る
  - Claude Code の Bash の `sed -i` や `cat > file`、Codex のシェルの `apply_patch` 以外の書き込みは、編集に数えない
- Codex の code mode は、JavaScript を文字列として読むだけ
  - `tools["apply_patch"](...)` のような書き方、関数に包んだ呼び出し、`tools` を別の名前に入れた呼び出しは読まない
  - コメントや文字列の中の `tools.apply_patch(` も、呼び出しに数える
  - `if` で呼ばれなかった呼び出しも、書いてあれば数える
  - `tools.exec_command(` 以外のシェルの道具（`tools.shell_command(` など）は読まない
  - `exec_command` の結果を出力に書かなかったスクリプトは、終了コードが分からない
  - `cmd` の値を編集の前に変数に入れ、編集の後にその変数で検証を流すと、検証なしで終えたに数える。編集の後の文に検証のコマンドの文字列が無いため
  - 1回の `exec` の中では、どの `tools.apply_patch(` も `input` の全体のパスを持つ。同じ `exec` でコードを直し、検証し、文書を直すと、文書の編集もコードのパスを持つので、`--edit-pattern` を渡しても検証なしで終えたに数える
- 検証はシェルのコマンドだけで見る
  - MCP の道具や、Claude Code の Bash 以外の道具で流した検証は数えない
- 1つのターンは、人の次の依頼までを指す
  - バックグラウンドの作業の通知で続いた応答も、同じターンに入る
- 最後のターンは、ログの終わりで終わったとみなす
  - 動いている最中のセッションを読むと、検証の前のターンも、検証なしで終えたターンに数える
- 中断の印が残らない終わり方（端末ごと閉じたときなど）があれば、そのターンは検証なしで終えたターンに数える
- Codex の `exec_command` で動かし続けたコマンドの終了コードは、後の `write_stdin` の出力に出るが、元の呼び出しと結び付けないので、結果の分からないに数える
- Codex のセッションを fork したときに、前の記録が新しいファイルに写るなら、同じターンを2回数える（Claude Code のような `uuid` での重なりの除き方をしていない）

## 確かめていないこと

- 本物のログで、取りこぼしと誤検知がどれだけあるか
  - fixture は、手で書いたキーの形をまねただけ
- Claude Code の次の点
  - 中断の印（`[Request interrupted by user`）の記録の形と、どの版でも同じか
  - スラッシュコマンドの記録が `<command-name>` か `<command-message>` で始まるか
  - Bash が0以外で終わったときに、`tool_result` の `is_error` が必ず true になるか
  - 再開したセッションが、前の記録を同じ `uuid` のまま別のファイルに写すか
- Codex の次の点
  - 古い版のログに、ここで並べていない `user` の役の印があるか
  - code mode の `exec` の、`tools.<名前>(` 以外の呼び出し方がどれだけあるか
  - `js`（`node_repl`）の引数の形と、ファイルを書き換えられるか
  - fork したセッションが前の記録を写すか
  - ログの圧縮が既定で有効か（`core/src/thread_store_builder.rs` は、圧縮が有効なときだけ圧縮の処理を動かす）
  - `thread_source` の `Feature` に入る、`automation` 以外の値
  - `thread_source` を書き始めた版より前の自動実行のセッション。キーが無いので、人が始めたセッションに数える

## 参照資料

Codex の記録の形は、openai/codex の main の commit `e1bf98a10c83` と、タグ `rust-v0.58.0` で確かめた

- 依頼から除く文の印
  - [contextual_user_message.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/context/contextual_user_message.rs)（どの印に当たれば除くか）と、同じディレクトリの [user_instructions.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/context/user_instructions.rs) / [turn_aborted.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/context/turn_aborted.rs) などの印
  - [protocol.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/protocol/src/protocol.rs)（`<environment_context>` などの印、`SessionSource` の `subagent`、`ThreadSource` の `subagent`）
  - [rust-v0.58.0 の event_mapping.rs](https://github.com/openai/codex/blob/rust-v0.58.0/codex-rs/core/src/event_mapping.rs)（古い版の `<user_instructions>` と `<environment_context>`）
- 道具の名前と引数
  - [shell_spec.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/handlers/shell_spec.rs)（`exec_command` の `cmd`）と [apply_patch_spec.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/handlers/apply_patch_spec.rs)（freeform の `apply_patch`）
  - [rust-v0.58.0 の tools/spec.rs](https://github.com/openai/codex/blob/rust-v0.58.0/codex-rs/core/src/tools/spec.rs)（`shell` の配列、`shell_command` の文字列、`container.exec` を `shell` と同じ処理に回す登録）と [apply_patch.rs](https://github.com/openai/codex/blob/rust-v0.58.0/codex-rs/core/src/tools/handlers/apply_patch.rs)（関数の `apply_patch` の `input`）
  - [invocation.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/apply-patch/src/invocation.rs)（シェルで呼ぶ `apply_patch` と `applypatch`、`cd x && apply_patch` の形）
  - [models.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/protocol/src/models.rs)（`local_shell_call` の `action.command`）
- 終了コード
  - [tools/context.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/context.rs)（`Process exited with code`）と [tools/mod.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/mod.rs)（`Exit code:`）
  - [rust-v0.58.0 の tools/mod.rs](https://github.com/openai/codex/blob/rust-v0.58.0/codex-rs/core/src/tools/mod.rs)（JSON の `metadata.exit_code`）
  - [rollout/src/policy.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/rollout/src/policy.rs)（`ExecCommandEnd` のイベントはログに残らないので、終了コードは道具の出力から読む）
- code mode の `exec`
  - [code-mode-protocol/src/lib.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/code-mode-protocol/src/lib.rs)（道具の名前 `exec` と `wait`）
  - [code-mode-protocol/src/description.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/code-mode-protocol/src/description.rs)（`tools` から道具を呼ぶこと、`text` が `JSON.stringify` で文字列にすること、`notify` が同じ呼び出しに出力を足すこと）
  - [core/src/tools/code_mode/execute_spec.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/code_mode/execute_spec.rs)（freeform の道具として登録すること）
  - [core/src/tools/code_mode/mod.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/code_mode/mod.rs)（`Script completed` / `Script failed` / `Script running with cell ID`）
  - [shell_spec.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/tools/handlers/shell_spec.rs)（`exec_command` の結果の型の `exit_code`）
  - [core/src/session/mcp.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/session/mcp.rs) と [ext/guardian-v2/src/async_scorer/observation.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/ext/guardian-v2/src/async_scorer/observation.rs)（`js` は `node_repl` の接続の MCP の道具）
- 圧縮した記録
  - [rollout/src/compression.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/rollout/src/compression.rs)（7日より古い rollout を `.jsonl.zst` にする `MIN_ROLLOUT_AGE`、同じ名前の `.jsonl` を先に使う `existing_rollout_path`）
  - [core/src/thread_store_builder.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/core/src/thread_store_builder.rs)（圧縮が有効なときだけ圧縮の処理を動かす）
  - [Python の compression.zstd](https://docs.python.org/3/library/compression.zstd.html)（3.14で足された標準のモジュール）
- 人が始めていないスレッド
  - [protocol.rs](https://github.com/openai/codex/blob/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs/protocol/src/protocol.rs)（`enum ThreadSource` と、`SessionMeta` の `thread_source`、`Feature("automation")` のテスト）
- [Claude Code の `.claude` ディレクトリ（Cleaned up automatically）](https://code.claude.com/docs/en/claude-directory#cleaned-up-automatically)（`cleanupPeriodDays` の既定30日）
- [BOBA（arXiv 2611.02207）](https://arxiv.org/abs/2611.02207)（付録 F.6.4）
- [Demystifying evals for AI agents（Anthropic）](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)

## 出典

「セッションの記録に、終える前にテストを呼んだかのような速い検査を当てる」という考え方は、次の投稿による

- X の投稿、Google Cloud Tech、2026-12-07 https://x.com/GoogleCloudTech/status/2129999268446400616
