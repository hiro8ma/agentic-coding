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
- 文字列に当てるだけなので、`echo pytest` や `pip install pytest` も検証に数える
- `ruff format` は整形なので数えず、`ruff check` だけを数える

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

`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` を読む
道具の名前と引数の形は、公開の openai/codex のソースで確かめた（下の「参照資料」）

| 種類 | 記録 | 読むところ |
|---|---|---|
| 依頼 | `response_item` で `payload.type` が `message`、`payload.role` が `user` | `input_text` のブロック |
| 編集 | `custom_tool_call` か `function_call` で `name` が `apply_patch` | なし |
| 編集 | シェルのコマンドが `apply_patch` か `applypatch` で始まるか、`&&` の後に続く（`cd x && apply_patch`） | なし |
| シェル | `function_call` で `name` が `exec_command` | `arguments.cmd`（文字列） |
| シェル | `function_call` で `name` が `shell_command` | `arguments.command`（文字列） |
| シェル | `function_call` で `name` が `shell` か `container.exec` | `arguments.command`（配列） |
| シェル | `local_shell_call` | `action.command`（配列） |
| 結果 | 同じ `call_id` の `function_call_output` か `custom_tool_call_output` | `output` |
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

```text
$ python3 tools/trace-check/trace_check.py tools/trace-check/fixtures --split-at 2026-11-20 --utc-offset +09:00
# trace-check

読んだファイル6件（Claude Code 2 / Codex 2 / 形の分からない2）
サブエージェントのファイル2件は数えない
依頼のターン11件（うち編集の無いターン2件）
検証のコマンドの正規表現 \b(pytest|go (test|vet)|make (test|check|lint|all-ci|ci)|(npm|pnpm|yarn|bun) (run )?test|cargo (test|clippy)|python3? -m (unittest|pytest)|ruff check|tsc|golangci-lint)\b
日付はUTC+09:00で切る

## 集計

| 期間 | エージェント | 編集のあるターン | 検証なしで終えた | 率 | 失敗のまま終えた | 結果の分からない | 中断（数えない） |
|---|---|---|---|---|---|---|---|
| 2026-11-20 より前 | Claude Code | 3 | 1 | 33.3% | 1 | 0 | 0 |
| 2026-11-20 より前 | Codex | 1 | 0 | 0.0% | 0 | 0 | 0 |
| 2026-11-20 より前 | 合計 | 4 | 1 | 25.0% | 1 | 0 | 0 |
| 2026-11-20 以降 | Claude Code | 1 | 1 | 100.0% | 0 | 0 | 1 |
| 2026-11-20 以降 | Codex | 2 | 1 | 50.0% | 1 | 0 | 1 |
| 2026-11-20 以降 | 合計 | 3 | 2 | 66.7% | 1 | 0 | 2 |

率は、検証なしで終えたターンを、編集のあるターンで割ったもの
率の差が偶然かどうかは判定しない

## 最後の編集の後に検証のコマンドを流さずに終えたターン

| エージェント | セッション | 時刻 | 最後の編集 |
|---|---|---|---|
| Claude Code | 5e551011-0000-4000-8000-00000000c1a0 | 2026-11-18T11:00:00+09:00 | Write |
| Claude Code | 5e551011-0000-4000-8000-00000000c1a0 | 2026-11-21T10:00:00+09:00 | Edit |
| Codex | 5e551011-0000-4000-8000-00000000c0d0 | 2026-11-21T15:00:00+09:00 | shell(apply_patch) |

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
| `verify_pattern` / `utc_offset` / `since` / `until` / `split_at` | 使った設定。`utc_offset` の null は、この端末のタイムゾーン |
| `files` | `total` / `claude` / `codex` / `unknown`（形の分からない）/ `subagent` の件数と、`unknown_paths` |
| `turns` / `no_edit_turns` / `duplicate_turns` / `undated_turns` | 数えたターン、うち編集の無いターン、別のファイルと重なって除いたターン、時刻が無く期間を決められずに除いたターン |
| `summary` | 期間（`all` / `before` / `after`）とエージェント（`claude` / `codex` / `all`）ごとの `edit_turns` / `unverified` / `rate`（0から1。分母が0なら null）/ `failed` / `unknown_result` / `aborted` |
| `unverified` / `failed` | 該当のターンの `agent` / `session` / `time` / `last_edit_tool` / `period`。`--show-request` で `request` を足す |

| 終了コード | 意味 |
|---|---|
| 0 | 期間の中に、検証なしで終えたターンも、失敗のまま終えたターンもない |
| 1 | どちらかがある |
| 2 | パスが無い / `.jsonl` が1件も無い / 読んだファイルがすべて形の分からないファイル / 日付か `--utc-offset` か正規表現か `--max-chars` の誤り / `--since` が `--until` より後 |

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
| `PATH` | ログのファイルか、その上のディレクトリ。ディレクトリは下の `.jsonl` をすべて読む。1つ以上が要る |
| `--verify-pattern REGEX` | 検証のコマンドに当てる正規表現 |
| `--since YYYY-MM-DD` | この日以降のターンだけを数える（この日を含む） |
| `--until YYYY-MM-DD` | この日までのターンだけを数える（この日を含む） |
| `--split-at YYYY-MM-DD` | この日より前と、この日以降に分けて並べる |
| `--utc-offset ±HH:MM` | 日付を切るときの UTC からの差。既定はこの端末のタイムゾーン |
| `--json` | JSON で出す |
| `--show-request` | 該当のターンの依頼の本文も出す |
| `--max-chars N` | `--show-request` で出す文字数の上限。既定は60 |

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
30件のテスト（74件のサブテスト）が Python 3.9.6と3.15.0で通り、ruff check と ruff format で確かめた

次のように壊すと、テストが落ちることも確かめた
壊した実装は、リポジトリの外の複製で試した

41通り壊し、41通りでテストが落ちた（Python 3.15.0と3.9.6の両方）

| 壊したところ | 落ちたテスト |
|---|---|
| `isMeta` などのフラグを見ない | fixture の集計 / README の出力 / 依頼でない記録 |
| `origin` を見ない | 依頼でない記録 |
| `origin` に `kind` が無ければ人の依頼に数える | 依頼でない記録 |
| `scheduledTaskId` と `wakeupSource` を見ない | 依頼でない記録 |
| `tool_result` の記録も依頼に数える | fixture の集計 / ターンの判定 / README の出力 / 依頼でない記録 / 依頼の記録 |
| タグで始まる文も依頼に数える | fixture の集計 / README の出力 / 依頼でない記録 |
| スラッシュコマンドを依頼に数えない | fixture の集計 / README の出力 / 依頼の記録 |
| サブエージェントの記録も読む | fixture の集計 / README の出力 / サブエージェントの編集 / サブエージェントだけのファイル / サブエージェントの検証 |
| Claude Code の中断の印を見ない | fixture の集計 / Claude Code の中断 / README の出力 |
| `is_error` を見ない | fixture の集計 / ターンの判定 / README の出力 |
| バックグラウンドの Bash も結果で決める | ターンの判定 |
| 最初の編集から後を見る | fixture の集計 / ターンの判定 / README の出力 |
| 編集の前の検証も数える | fixture の集計 / ターンの判定 / README の出力 |
| 最初の検証で成否を決める | ターンの判定 |
| 中断したターンも判定する | Codex の中断 / fixture の集計 / Claude Code の中断 / README の出力 |
| `--split-at` の日を前に入れる | 日付の境目と UTC との差 |
| UTC との差を使わず UTC で切る | `--since` と `--until` / 日付の境目と UTC との差 |
| `--since` の日を含めない | `--since` と `--until` |
| `--until` の日を含めない | `--since` と `--until` |
| 時刻の無いターンも期間に入れる | 時刻の無いターン |
| Codex の印の一覧を見ない | Codex の依頼でない文 / fixture の集計 / README の出力 |
| Codex のタグで囲んだ文を見ない | Codex の依頼でない文 |
| Codex のタグを閉じなくても除く | 画像の札 |
| シェルの `apply_patch` を編集に数えない | Codex の編集の形 / fixture の集計 / README の出力 |
| `cd x &&` の後の `apply_patch` を見ない | Codex の編集の形 |
| `\|` や `;` の後の `apply_patch` も編集に数える | Codex の編集の形 |
| `bash -lc` の中を取り出さない | Codex の編集の形 / fixture の集計 / README の出力 |
| `exec_command` の `cmd` を読まない | Codex の依頼でない文 / Codex の編集の形 / fixture の集計 / README の出力 / Codex の検証と終了コード |
| `local_shell_call` を読まない | fixture の集計 / README の出力 / Codex の検証と終了コード |
| JSON の `metadata.exit_code` を読まない | fixture の集計 / README の出力 / Codex の検証と終了コード |
| `Process exited with code` を読まない | README の出力 / Codex の検証と終了コード |
| Codex のサブエージェントを除かない | Codex のサブエージェント / fixture の集計 / README の出力 |
| Codex の `turn_aborted` を見ない | Codex の中断 / fixture の集計 / README の出力 |
| `uuid` の重なりを除かない | 重なった依頼 |
| 該当があっても0を返す | 読めない行 / `--verify-pattern` / Codex の編集の形 / fixture の集計 / ターンの判定 / 依頼の記録 / 形の分からないファイル |
| 失敗のまま終えたターンを終了コードに入れない | ターンの判定 |
| 形の分からないファイルだけでも0を返す | 形の分からないファイル |
| 依頼の本文をいつも出す | 一覧の欄 / 依頼の本文 |
| 依頼の本文を切らない | 依頼の本文 |
| 一覧を切らない | 長い一覧 |
| `--since` と `--until` の逆転を受け付ける | 入力の誤り |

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

- 編集は編集の道具だけで見る
  - Claude Code の Bash の `sed -i` や `cat > file`、Codex のシェルの `apply_patch` 以外の書き込みは、編集に数えない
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
  - fork したセッションが前の記録を写すか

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
- [BOBA（arXiv 2611.02207）](https://arxiv.org/abs/2611.02207)（付録 F.6.4）
- [Demystifying evals for AI agents（Anthropic）](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)

## 出典

「セッションの記録に、終える前にテストを呼んだかのような速い検査を当てる」という考え方は、次の投稿による

- X の投稿、Google Cloud Tech、2026-12-07 https://x.com/GoogleCloudTech/status/2129999268446400616
