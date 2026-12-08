# repeat-scan

Claude Code と Codex のセッションのログから、人が打った依頼のうち、3回以上繰り返したのにスキルが使われなかったものを出す
近い依頼のまとめ方は文字の重なりで決め、LLM は使わない
同じログには毎回同じ答えを返す
Python 3.9以降の標準ライブラリだけで動く

## なぜ作ったか

同じ作業を何度も頼むなら、その作業はスキルかスクリプトにする候補になる
NTT ドコモビジネスの Engineers' Blog の記事（2026-12-08）は、「同じ作業が3回以上ありそうなら」をその合図にしている

記事の規則は、これから3回以上ありそうかの見込みで決める
この道具は、見込みの根拠として、これまでに3回以上頼んだかを数える

どの依頼が3回目かは、記憶では数えにくい
別の日、別のリポジトリ、別の道具（Claude Code と Codex）で頼んだものは、同じ作業だと気づきにくい
この道具は、セッションのログを読み、3回以上出た依頼のうち、スキルが1回も使われなかったものを並べる

Claude Code には、使い方を振り返る `/insights` がある

| | `/insights` | repeat-scan |
|---|---|---|
| 数え方 | LLM で分析する | 決まった規則で数える |
| トークン | 使う（いつものセッションと同じプランか API の利用に数える） | 使わない |
| 読むもの | このマシンの Claude Code の最近のセッション。1回で、まだ分析していないセッションを最大200件。とても短いセッションは飛ばす | Claude Code と Codex のログのファイルすべて |
| 出すもの | 何に取り組んだか、つまずいたところ、使い方の提案を書いた HTML の報告 | 繰り返した依頼と、その依頼でスキルが使われたか |

数えられる期間は、ログが残っている期間に限られる
Claude Code は、`cleanupPeriodDays`（既定30日）より古いセッションの記録（`projects/<project>/<session>.jsonl`）を消す
30日より前に頼んだ回は数えられない

## 拾う依頼

### Claude Code

`~/.claude/projects` の下の `*.jsonl` を読む
1行が1つのレコードで、`type` が `user` のレコードだけを依頼の候補にする

次のレコードは依頼に数えない
上から順に当て、最初に当たった理由で数える

| 理由 | 条件 |
|---|---|
| `tool_result` | `message.content` のブロックに `tool_result` がある |
| `meta` | `isMeta` が true（スキルの本文の展開など） |
| `compact_summary` | `isCompactSummary` が true |
| `sidechain` | `isSidechain` が true（サブエージェントの会話） |
| `transcript_only` | `isVisibleInTranscriptOnly` が true |
| `non_human_origin` | `origin.kind` が `human` 以外（`task-notification` / `peer` など）。`origin` の無い版は人の依頼として数える |
| `scheduled` | `scheduledTaskId` か `wakeupSource` がある |
| `tagged` | 本文が `<名前>` で始まり、本文のどこかに `</名前>` がある（`<task-notification>` / `<system-reminder>` / `<local-command-stdout>` など）。`<div> を中央に寄せて` のように閉じタグの無いものは依頼に数える |
| `interrupted` | 本文が `[Request interrupted by user` で始まる |
| `no_text` | 文字が無い（画像だけなど） |
| `duplicate` | 同じ `uuid` のレコードを前に読んだ |

本文が `<command-name>` か `<command-message>` で始まり、`<command-name>/名前</command-name>` を含むものは、スラッシュコマンドの依頼として数える
依頼の文は `/名前 引数` にし、スキルが使われた依頼とする
スキルではない組み込みのコマンド（`/clear` など）も、スキルが使われた依頼に入る

### Codex

`~/.codex/sessions` の下の `rollout-*.jsonl` と `rollout-*.jsonl.zst` を読む
`type` が `response_item` で、`payload.type` が `message`、`payload.role` が `user` のものを依頼の候補にする

Codex は、AGENTS.md や環境の情報も user の役のメッセージとして入れる
どれを除くかは、公開の [openai/codex](https://github.com/openai/codex) のソース（commit `e1bf98a`、2026-12-08）に合わせた

- Codex は、ブロックのどれか1つが注入の文脈なら、そのメッセージを利用者の発言として扱わない（`core/src/event_mapping.rs` の `parse_user_message`）。この道具も同じにした
- 注入の文脈かは、`CONTEXTUAL_USER_FRAGMENT_MATCHERS`（`core/src/context/contextual_user_message.rs`）の一覧で決まる
- 多くは、前後の空白を除いた文が始まりの印で始まり、終わりの印で終わるか（大文字と小文字を区別しない）で見る（`context-fragments/src/fragment.rs` の `matches_marked_text`）

| 表に出す名前 | 始まり | 終わり | ソースの場所 |
|---|---|---|---|
| `AGENTS.md` | `# AGENTS.md instructions` | `</INSTRUCTIONS>` | `core/src/context/user_instructions.rs` |
| `user_instructions` | `<user_instructions>` | `</user_instructions>` | `protocol/src/protocol.rs` の定数。今のソースでは照合の一覧に無いが、古い版の rollout のために除く |
| `environment_context` | `<environment_context>` | `</environment_context>` | `core/src/context/world_state/environment.rs` |
| `agent_message_board_notification` | `<agent_message_board_notification>` | `</agent_message_board_notification>` | `core/src/context/agent_message_board_notification.rs` |
| `user_shell_command` | `<user_shell_command>` | `</user_shell_command>` | `core/src/context/user_shell_command.rs` |
| `turn_aborted` | `<turn_aborted>` | `</turn_aborted>` | `core/src/context/turn_aborted.rs` |
| `subagent_notification` | `<subagent_notification>` | `</subagent_notification>` | `core/src/context/subagent_notification.rs` |
| `codex_internal_context` | `<codex_internal_context` | `</codex_internal_context>` | `core/src/context/internal_model_context.rs` |
| `goal_context` | `<goal_context>` | `</goal_context>` | 同上（古い版の形） |
| `recommended_plugins` | `<recommended_plugins>` | `</recommended_plugins>` | `core/src/context/recommended_plugins_instructions.rs` |
| `hook_prompt` | `<hook_prompt` | `</hook_prompt>` | `protocol/src/items.rs` の `parse_hook_prompt_fragment` |
| `external_context` | `<external_キー>` | `</external_キー>` | `core/src/context/world_state/additional_context.rs` |
| `warning` | `Warning: apply_patch was requested via ` などの3つの警告の書き出し | なし | `core/src/context/legacy_*_warning.rs` |

- `<skill>` で始まり `</skill>` で終わるものは、スキルの注入として数える（下の「スキルが使われたか」）
- `## My request for Codex:` を含む依頼は、その前を落とす（`protocol/src/protocol.rs` の `strip_user_message_prefix` と同じ。Codex は依頼の前に置いた文脈をこの印で分ける）
- 画像の前後に入る `<image>` / `</image>` / `<image name=...>` のブロックは、文として読まない（`protocol/src/models.rs`）
- 要素の先頭に `<in-app-browser-context source="...">…</in-app-browser-context>` の札があれば、札を取り除き、残りを依頼の文にする。残りが空なら `injected:in_app_browser_context` として外す
  - この札は公開のソースに無い。デスクトップアプリのログで見た形（同じ要素の先頭に札があり、閉じタグの後に人が打った文が続く）に合わせた
  - 札の全体を注入として外すと、後ろの人の依頼まで落ちるので、上の表の「始まりと終わりの両方が合えば注入」とは分けた
  - 閉じタグの無い札と、要素の先頭に無い札は取り除かない
  - 取り除いた依頼の件数は、出力の注記と JSON の `stripped` に出す

セッションの最初の `session_meta` の `payload.source` が `exec` / `mcp` / `subagent` / `internal` のセッションは、依頼を数えない

- `subagent` と `internal` は、Codex のサブエージェントや内部の処理で、user の役の文は人ではなくエージェントか Codex が書いている
- `mcp` は、ほかのエージェントが MCP で Codex を呼んだもの
- `exec` は `codex exec` で、スクリプトや CI からも流せる。人が打った `codex exec` も数えない
- `cli` / `vscode` / ほかの値 / `source` の無いセッションは数える
- 出力に、セッションの数を `source` ごとに出す

同じ `session_meta` の `payload.thread_source` が `user` でないセッションも、依頼を数えない
`thread_source` の無いセッション（古い版）は数える

- `thread_source` は `source` とは別のキーで、ソースのコメントでは、スレッドの出どころの分析用の分類（`protocol/src/protocol.rs` の `SessionMeta` と `ThreadSource`）
- 値は `user` / `subagent` / `guardian_review` / `memory_consolidation` と、それ以外の任意の文字列（`ThreadSource::Feature`）。ソースのテストには `automation` がある
- デスクトップアプリの自動実行（Automations）のセッションは、`source` が `vscode` で `thread_source` が `automation` になり、`source` だけでは外れない。自動実行は同じ依頼の文を毎回送るので、外さないと上位の候補を占める
- 出力に、セッションの数を `thread_source` ごとに出す

同じ時刻で同じ本文の依頼は、2回目からを `duplicate` として数えない

## スキルが使われたか

依頼から次の人の依頼までを1つのターンとし、そのターンで次の印があれば、その依頼でスキルが使われたとする
間に挟まる、依頼に数えないレコード（`task-notification` など）では区切らない

| 道具 | 印 | 確かさ |
|---|---|---|
| Claude Code | 依頼がスラッシュコマンド | 決まる |
| Claude Code | `type` が `assistant` のレコードに、`name` が `Skill` の `tool_use` がある（`input.skill` がスキルの名前）。`isSidechain` が true のレコードは見ない | 決まる |
| Codex | `<skill>` の注入がある（`<name>` がスキルの名前） | 決まる |
| Codex | `function_call`（`apply_patch` を除く）の `arguments` か、`local_shell_call` の `action` に `ディレクトリ/SKILL.md` がある（ディレクトリの名前をスキルの名前にする） | 推し量る |

Codex の `<skill>` の注入は、利用者が `$名前` などでスキルを名指ししたときに入る（`skills/src/mentions.rs`）
`core/src/session/turn.rs` は、利用者の入力を記録した後に、スキルの本文（`ext/skills/src/fragments.rs` の `SkillInstructions`）を user の役のメッセージとして記録する
そのため、直前の依頼に印を付ける

Codex は、モデルが自分で SKILL.md を読んだときも、スキルが使われたと数えている（`skills/src/invocation.rs` の `detect_implicit_skill_invocation_for_command`）
Codex は、読んだファイルが登録したスキルの SKILL.md かを、スキルの一覧と照らして決める
ログにはスキルの一覧が無いので、この道具はパスの形だけで見る

## 近い依頼のまとめ方

依頼の文を、次の順に正規化する

1. NFKC で全角の英数字を半角にする
2. フェンスのコードと、`` ` `` で囲んだコードを落とす
3. URL（`https://...` など）を落とす
4. `/` か `\` を含む英数字のパス（`src/cart.py` / `~/work/a` / `C:\x`）を落とす。和文の文字が続いても、パスの部分だけを落とす
5. 数字を落とす
6. 英字を小文字にし、英数字と和文の文字でないもの（記号と句読点）を空白にする
7. 空白を1つにまとめ、和文の文字の隣の空白を詰める（和文は空白で語を区切らないので、句読点から生まれた空白を語の区切りにしない）

正規化した後の文字（空白を除く）が `--min-chars`（既定4）より少ない依頼は外す
「はい」「ok」「続けて」のような返事が、まとまりの上位を占めないようにするため

近さは、空白で区切った語ごとに隣り合う2文字の組（bigram）を作り、その集合の Jaccard 係数（重なりの数を、和の数で割ったもの）で測る
和文は空白で区切らないので、日本語の依頼は文全体の文字の組で比べ、英語の依頼は語の中の文字の組で比べることになる

まとめ方は次のとおり

- 依頼を時刻の順に並べ、正規化した文が同じ依頼を先にまとめる
- 最初に出た依頼をまとまりの代表にする
- 後の依頼は、代表との近さが `--threshold`（既定0.4）以上のまとまりのうち、いちばん近いものに入れる。同じ近さなら先にできたまとまりに入れる
- どのまとまりにも入らなければ、新しいまとまりの代表にする

まとまりを3つの欄に分ける

| 欄 | 条件 |
|---|---|
| 候補 | `--min-count`（既定3）回以上、2つ以上のセッション、スキルが1回も使われていない |
| スキルが使われたまとまり | `--min-count` 回以上、2つ以上のセッション、スキルが1回でも使われた。件数だけを出す |
| 1つのセッションだけに出たまとまり | `--min-count` 回以上、1つのセッション。件数だけを出す |

1つのセッションの中の繰り返しは、同じ作業の言い直しや続きと区別できないので、候補にしない

### 閾値を決めた組

既定の0.4は、架空の依頼の組で決めた
組は `test_repeat_scan.py` の `test_default_threshold_on_labeled_pairs` にあり、テストは既定の閾値でこの分け方になることと、下の2つの表に書いた近さを確かめる

| 組 | 数 | 近さ |
|---|---|---|
| 同じ作業の言い換え（日本語9組、英語4組） | 13 | 最小0.417（「週報を作って」と「今週の週報を作ってください」） |
| 違う作業（日本語8組、英語3組） | 11 | 最大0.333（「lint を流して直して」と「lint の設定を見直して」） |

同じ作業を1組も落とさず、違う作業を1組も混ぜない範囲は0.333より上で0.417以下で、その中の0.4にした
同じ作業の取りこぼしは出力に出ず気づけないが、違う作業が混ざると候補の依頼の一覧に出て気づけるので、範囲の上の端に寄せた

次の3組は、どの閾値でも分けられないので、限界として同じテストに入れた

| 組 | 近さ | 既定での扱い |
|---|---|---|
| summarize the meeting notes / translate the meeting notes（語が1つ違う、違う作業） | 0.444 | まとまる |
| 週報を作って / 日報を作って（1文字違う、違う作業） | 0.667 | まとまる |
| 変更をコミットして push して / コミットしてプッシュして（書き方の揺れ、同じ作業） | 0.278 | まとまらない |

## 出力

`fixtures/` は架空の店とブログの作業のログで、キーの形だけを本物に合わせた
流した出力は次のとおり

```text
$ python3 tools/repeat-scan/repeat_scan.py --claude tools/repeat-scan/fixtures/claude --codex tools/repeat-scan/fixtures/codex
# repeat-scan

| 道具 | 場所 | ファイル | 形の分からないファイル | 読めない圧縮のファイル | 読めないファイル | 数えた依頼 | スキルが使われた依頼 |
|---|---|---|---|---|---|---|---|
| Claude Code | tools/repeat-scan/fixtures/claude | 5 | 1 | 0 | 0 | 9 | 2 |
| Codex | tools/repeat-scan/fixtures/codex | 4 | 0 | 0 | 0 | 3 | 2 |

- Codex のセッションの source は cli 1 / exec 1 / vscode 2（exec / mcp / subagent / internal のセッションの依頼は数えない）
- Codex のセッションの thread_source は automation 2 / none 1 / user 1（user と、thread_source の無いセッションの依頼だけを数える）
- 先頭の in-app-browser-context の札を取り除いて数えた Codex の依頼は1件

近い依頼は、文字の bigram の Jaccard 0.4以上でまとめる
3回以上で、2つ以上のセッションに出たまとまりのうち
- スキルが1回も使われなかったまとまり（候補）は1件
- スキルが使われたまとまりは1件
3回以上で、1つのセッションだけに出たまとまりは1件

決まった規則で数え、依頼の意味は見ない

## 依頼から外したレコード

| 道具 | 理由 | 件数 |
|---|---|---|
| Claude Code | 同じレコードを2回読んだ（uuid か時刻と本文が同じ） | 1 |
| Claude Code | content が tool_result のブロック | 1 |
| Claude Code | isMeta が true | 1 |
| Claude Code | isSidechain が true | 1 |
| Claude Code | origin.kind が human 以外 | 1 |
| Claude Code | scheduledTaskId か wakeupSource がある | 1 |
| Claude Code | タグで始まる本文（<system-reminder> など） | 1 |
| Claude Code | 中断の印（[Request interrupted by user） | 1 |
| Claude Code | 正規化した後の文字が --min-chars 未満 | 1 |
| Codex | <skill> の注入（直前の依頼にスキルの印を付けた） | 1 |
| Codex | 注入された文脈（AGENTS.md） | 1 |
| Codex | 注入された文脈（environment_context） | 1 |
| Codex | 注入された文脈（in_app_browser_context） | 1 |
| Codex | 注入された文脈（turn_aborted） | 1 |

## 候補

| # | 回数 | セッション | 道具 | 最初 | 最後 | 代表の文 |
|---|---|---|---|---|---|---|
| 1 | 3 | 3 | Claude Code 2 / Codex 1 | 2026-11-02 | 2026-11-20 | PR の説明を書いて |

## 候補の依頼

### 1

- 2026-11-02 Claude Code aaaaaaaa PR の説明を書いて
- 2026-11-09 Claude Code bbbbbbbb この PR の説明を書いてください
- 2026-11-20 Codex eeeeeeee PR の説明を書いて https://example.com/shop/pull/12
```

- fixture の中では、次のように分かれる
  - 「PR の説明を書いて」は、Claude Code の2つのセッションと Codex の1つのセッションに出て、スキルが使われていないので候補になる。`codex exec` のセッションの同じ依頼は数えない
  - 「昨日のエラーの件数を表にまとめて」は2つのセッションに3回出るが、`thread_source` が `automation` のセッションなので数えない
  - Codex の「README の誤字を直して」は、先頭の in-app-browser-context の札を取り除いて数える。札だけのメッセージは外す
  - 「write the weekly report」は3回出るが、スラッシュコマンドの `/weekly-report` と `Skill` の `tool_use` があるので、スキルが使われたまとまりになる
  - 「テストを流して、落ちたら直して」は3回出るが、1つのセッションだけなので候補にしない
  - `dddddddd` で始まるファイルの1行目は、`aaaaaaaa` で始まるファイルの依頼を同じ `uuid` で写したもので、1回に数える
  - `export.jsonl` は `type` のあるレコードを持たないので、形の分からないファイルに数える
- 表の「数えた依頼」は、外したレコードと短い依頼を除いた数
- 時刻はログの `timestamp` の文字列をそのまま使い、日付はその先頭10文字にする
- 候補の依頼の行は、日付 / 道具 / セッションの ID の先頭8文字 / 文。1つの候補に10件まで並べ、残りは件数だけを書く
- 文は `--max-chars`（既定60文字）で切り、改行は空白にする
- プロジェクトのディレクトリの名前とファイルのパスは出さない。セッションの ID でファイルを探す

`--json` を付けると、次の形で出す
文は JSON でも `--max-chars` で切る

| キー | 中身 |
|---|---|
| `settings` | `threshold` / `min_count` / `min_sessions` / `min_chars` / `max_chars` |
| `sources.claude` / `sources.codex` | `roots`（書いたとおりの場所）/ `notes` / `files` / `unknown_shape_files` / `compressed_unreadable_files` / `unreadable_files` / `bad_lines`（JSON として読めない行）/ `requests` / `skill_used_requests` / `excluded`（理由ごとの件数。Codex の注入は `injected:名前`）。Codex には `sessions_by_source` / `sessions_by_thread_source` / `stripped`（先頭の札を取り除いて数えた依頼の件数。`in_app_browser_context`）も足す |
| `summary` | `candidates` / `skill_used_clusters` / `single_session_clusters` |
| `candidates` | `count` / `sessions` / `by_source` / `first` / `last`（時刻）/ `representative` / `members`（`source` / `session` / `timestamp` / `text`） |

| 終了コード | 意味 | 出し先 |
|---|---|---|
| 0 | 候補が無い | stdout |
| 1 | 候補がある | stdout |
| 2 | 数えられない | stderr |

終了コード2になるのは次のとき
件数0と報告して、読めていないことを隠さないため

- 引数が誤っている（閾値が0以下か1を超える / `--min-count` が2より小さい / `--min-chars` か `--max-chars` が1より小さい / 知らない引数）
- `--claude` か `--codex` に渡した場所が無い、またはログのファイルが1件も無い
- 読むファイルが1件も無い（既定の場所がどちらも無いときを含む）
- どちらかの道具で、ファイルがあるのに、どれも読めなかった（形の分からないファイル / 読めない圧縮のファイル / 読めないファイルだけ）
- 人の依頼を1件も拾えなかった

## 使う

```bash
python3 tools/repeat-scan/repeat_scan.py
python3 tools/repeat-scan/repeat_scan.py --json > repeat.json
python3 tools/repeat-scan/repeat_scan.py --codex ~/.codex/sessions --codex ~/.codex/archived_sessions
python3 tools/repeat-scan/repeat_scan.py --threshold 0.5 --min-count 4
```

| 引数 | 動き |
|---|---|
| なし | `~/.claude/projects` と `~/.codex/sessions` を読む。無い場所は注記にして飛ばす |
| `--claude DIR` | Claude Code のセッションのディレクトリ。何度でも付けられる |
| `--codex DIR` | Codex のセッションのディレクトリ。何度でも付けられる |
| `--threshold X` | 同じ依頼とみなす近さの下限。0より大きく1以下。既定0.4 |
| `--min-count N` | 候補にする回数の下限。2以上。既定3 |
| `--min-chars N` | 正規化した後の文字がこれより少ない依頼を外す。既定4 |
| `--max-chars N` | 出す文を切る長さ。既定60 |
| `--json` | JSON で出す |

`--claude` か `--codex` を1つでも付けると、既定の場所は読まず、付けた場所だけを読む
`~` は展開する

既定の `--min-chars`（4）では、「push して」「どういうこと？」のような短い相づちや確認も候補に出る（正規化した後はどちらも6文字）
スキルの候補を探すときは、`--min-chars 8` のように上げて絞る
上げるほど、「PR の説明を書いて」（正規化した後は9文字）のような短い本物の依頼も外れる

## テスト

```bash
python3 -m unittest discover -s tools/repeat-scan
```

33件のテスト（117件のサブテスト）が、Python 3.9.6 / 3.14.8 / 3.15.0で通ることを確かめた
ruff check と ruff format も通した

テストは一時のディレクトリにログを書き、HOME を空のディレクトリにして流す
既定の場所が、テストを流す人の本物のログを指さないようにするため
fixture とテストのログは架空の内容で、キーの名前と値の種類だけを本物に合わせた

次のように実装を壊すと、テストが落ちることも確かめた
壊すときは、リポジトリの外の写しで1か所ずつ壊し、このディレクトリの実装は変えていない
Python 3.15.0では77通りのすべてで落ちた
Python 3.9.6では、`compression.zstd` が無く、圧縮のログを読む側のテストが流れないので、表の圧縮の2通りが落ちず、75通りで落ちた

| 壊したところ | 落ちたテスト |
|---|---|
| tool_result を外さない | 外す規則 / README の出力の例 |
| isMeta を見ない | 外す規則 / 入力の誤り / README の出力の例 |
| isCompactSummary を見ない | 外す規則 |
| isSidechain の user を見ない | 外す規則 / README の出力の例 |
| isVisibleInTranscriptOnly を見ない | 外す規則 |
| origin.kind を見ない | 外す規則 / README の出力の例 / Skill の tool_use とターン |
| origin の無いレコードを外す | 欄の分け方 / 既定の場所 / 外す規則 / 終了コード ほか13件 |
| wakeupSource を見ない | 外す規則 |
| タグの閉じを求めない | 依頼に数えるもの |
| タグで始まる本文を外さない | 外す規則 / README の出力の例 |
| 中断の印を外さない | 外す規則 / README の出力の例 |
| スラッシュコマンドをタグとして外す | README の出力の例 / スラッシュコマンド |
| command-message が先の形を読まない | README の出力の例 / スラッシュコマンド |
| スラッシュコマンドにスキルの印を付けない | README の出力の例 / スラッシュコマンド |
| Skill の tool_use を見ない | 欄の分け方 / README の出力の例 / Skill の tool_use とターン |
| sidechain の assistant の Skill も数える | Skill の tool_use とターン |
| 依頼に数えないレコードでターンを区切る | Skill の tool_use とターン |
| 同じレコードを除かない | README の出力の例 / 写したレコード |
| 注入の印の終わりを見ない | 印の始まりと終わり |
| AGENTS.md を除かない | Codex の注入 / README の出力の例 |
| 古い user_instructions を除かない | Codex の注入 |
| external を除かない | Codex の注入 |
| 警告を除かない | Codex の注入 |
| `<skill>` を依頼に数える | README の出力の例 / Codex のスキルの印 |
| `<skill>` の印を付けない | README の出力の例 / Codex のスキルの印 |
| SKILL.md の読み込みを見ない | README の出力の例 / Codex のスキルの印 |
| apply_patch も SKILL.md の読み込みに数える | Codex のスキルの印 |
| SKILL.md の後ろの文字を見ない | Codex のスキルの印 |
| local_shell_call を見ない | Codex のスキルの印 |
| 依頼の前の文脈を落とさない | 依頼の前の文脈と画像の札 |
| 画像の札を落とさない | 依頼の前の文脈と画像の札 |
| exec のセッションも読む | README の出力の例 / Codex の source |
| 辞書の source を名前にしない | Codex の source |
| thread_source を見ない | 自動実行のスレッド / README の出力の例 / Codex の thread_source |
| thread_source の無いセッションを外す | 場所の引数 / 圧縮のログ / 既定の場所 / 終了コード ほか10件 |
| 知っている thread_source だけを外す | Codex の thread_source |
| 文字列でない thread_source をそのまま名前にする | Codex の thread_source |
| session_meta の無いセッションの thread_source を数えない | Codex の thread_source |
| 札を取り除かない | 札を取り除く / README の出力の例 |
| 札の閉じを求めない | 札を取り除く / 札を残す / README の出力の例 |
| 要素の途中の札も取り除く | 札を残す |
| 札だけの依頼を no_text にする | 札を取り除く / README の出力の例 |
| 札を取り除いた件数を数えない | 札を取り除く / README の出力の例 |
| thread_source の注記を出さない | README の出力の例 |
| 札の注記を出さない | README の出力の例 |
| 注入の印の大文字と小文字を区別する | Codex の注入 |
| NFKC をしない | 正規化 |
| フェンスのコードを落とさない | 正規化 |
| インラインのコードを落とさない | 正規化 |
| URL を落とさない | 正規化 |
| パスを落とさない | 正規化 |
| パスの文字に和文を含める | 正規化 |
| 数字を落とさない | 正規化 |
| 小文字にしない | 語の中の bigram / 正規化 |
| 和文の隣の空白を詰めない | 語の中の bigram / 閾値を決めた組 / 正規化 |
| bigram を語をまたいで作る | 語の中の bigram / 閾値を決めた組 |
| 既定の閾値を0.3に下げる | 閾値を決めた組 / README の出力の例 |
| 既定の閾値を0.45に上げる | 閾値を決めた組 / README の出力の例 |
| 閾値ちょうどをまとめない | 閾値ちょうど |
| 最初に閾値を超えたまとまりに入れる | いちばん近いまとまり |
| 時刻の順に並べない | ファイルの順 |
| --min-count の境界を1つずらす | 自動実行のスレッド / 欄の分け方 / 終了コード / 札を取り除く ほか8件 |
| セッションの数を見ない | 欄の分け方 / README の出力の例 |
| スキルが使われたまとまりも候補にする | 欄の分け方 / README の出力の例 |
| 短い依頼を外さない | README の出力の例 / 短い依頼 |
| 形の分からないファイルを数えない | 形の分からないファイル / 形の分からないファイルだけ / README の出力の例 |
| どれも読めない道具があっても続ける | 形の分からないファイルだけ |
| 人の依頼が0件でも続ける | 入力の誤り |
| 明示の場所にファイルが無くても続ける | 入力の誤り |
| 無い既定の場所を誤りにする | 既定の場所 |
| --claude を付けても既定の場所を読む | 場所の引数 / 自動実行のスレッド / 欄の分け方 / 終了コード ほか12件 |
| 文を切らない | 文を切る |
| JSON の文を切らない | 文を切る |
| Python 3.14でも圧縮を読まない | 圧縮のログ |
| 同じ名前の .jsonl があっても .zst を読む | 圧縮のログ |
| 候補があっても0を返す | 自動実行のスレッド / 欄の分け方 / 終了コード / 日本語の言い換え ほか2件 |
| 閾値に0を受け付ける | 入力の誤り |

## 限界

### 依頼の意味は見ない

- 文字の重なりだけで比べる
  - 語が1つ違うだけの違う作業はまとまり、書き方の揺れ（push とプッシュ）はまとまらない（上の「閾値を決めた組」）
  - 長い依頼の一部だけが同じ作業でも、文全体の重なりが少なければまとまらない
- 代表の依頼とだけ比べる
  - 代表に遠く、まとまりの別の依頼に近い依頼は、そのまとまりに入らない
- 閾値は架空の組で決めた。本物のログでの取りこぼしと、違う作業が混ざる数は確かめていない

### スキルの判定

- Claude Code で、モデルが Read で SKILL.md を読んだだけの使い方は、スキルが使われたと数えない
- 組み込みのスラッシュコマンド（`/clear` など）も、スキルが使われたと数える
- Codex の SKILL.md の判定はパスの形だけを見る
  - SKILL.md を書き換えるシェルのコマンドも、スキルが使われたと数える
  - `cd` で入ったディレクトリの `SKILL.md` のように、ディレクトリの名前の無いパスは数えない
  - スキルの `scripts/` を流しただけの使い方は数えない（Codex はこれもスキルの使用に数える）
- ターンは次の人の依頼で区切る。依頼に数えない通知（`task-notification` など）の後のスキルの使用も、前の人の依頼に付ける

### 拾う依頼

- `tagged` は、本文の先頭のタグに閉じタグがあれば、後ろに人の文が続いても外す
- `codex exec` で人が打った依頼は数えない
- `type` が文字列のレコードが1件でもあれば、形の分かるファイルに数える
  - Claude Code が user のレコードの形を変えても、形の分からないファイルは増えず、数えた依頼が減るだけになる
  - 本物のログで流したら、数えた依頼の件数と、外したレコードの表を見て、拾えているかを確かめる
- Codex の自動実行や、アプリが足す文脈の札は、版によって形が変わる
  - 新しい形が出たら、上位の候補に同じ文の大量の繰り返しが無いかを見る
- Codex の `duplicate` は時刻と本文が同じものだけを除く。`session_meta` の `forked_from_id` などは見ない
- Claude Code の記録は既定で30日で消えるので、それより前の回は数えない
- 圧縮した Codex のログ（`.jsonl.zst`）は、Python 3.14以降の `compression.zstd` でだけ読む
  - Codex は、圧縮が有効なとき、7日より古い rollout を `.jsonl.zst` にする（`rollout/src/compression.rs` の `MIN_ROLLOUT_AGE`）
  - Python 3.13以前では、読めない圧縮のファイルの件数に出す
  - 同じ名前の `.jsonl` があれば、`.jsonl` だけを読む（Codex も `.jsonl` を先に使う）
- ファイルは1つずつ全体を読んでから数える
- Windows では動かしていない

## 確かめていないこと

- 本物の `~/.claude/projects` と `~/.codex/sessions` での動きの全体
  - キーの名前と値の種類だけを本物のログから取り出してもらい、fixture とテストをそれに合わせた。本文の形（タグの種類、スラッシュコマンドの書き方）は、取り出してもらっていない
  - 本物のログで1回流した結果から、Codex の自動実行のスレッドとアプリ内ブラウザーの札の扱いを足した。ほかの規則が漏れなく当たるかは確かめていない
- Claude Code で
  - `[Request interrupted by user` で始まるレコードの形と、それが `isMeta` などで外れているか
  - `<command-message>` が `<command-name>` より先に来る版があるか。どちらの順でも読むようにした
  - セッションの再開や分岐で、前のレコードが同じ `uuid` のまま別のファイルに写されるか。写される前提で `uuid` の重複を除く
  - `origin.kind` が取りうる値の一覧
- Codex で
  - 古い版の rollout で、`<skill>` の注入が依頼より前に記録されるか（`e1bf98a` では後）
  - ログの圧縮が既定で有効か（`core/src/thread_store_builder.rs` は `compression_enabled` のときだけ動かす）
  - デスクトップのアプリや IDE の拡張機能が `session_meta` の `source` と `thread_source` に書く値の一覧（自動実行の `vscode` と `automation` は本物のログで見た）
  - `thread_source` が `tui_side_chat`（`protocol/src/protocol.rs` の `ThreadSource::TUI_SIDE_CHAT`）のような、人が打つかもしれない機能のスレッドも外す。人が打ったものかは確かめていない
  - in-app-browser-context の札が、要素の途中や、別の要素として入る版があるか
  - 分岐したセッションの rollout に、元のセッションの依頼が写されるか
  - 古い版の、`type` と `payload` の封筒の無い rollout は、形の分からないファイルに数える。何月の版まで遡るかは確かめていない

## 参照資料

- [Claude Code のコスト（Analyze your usage patterns）](https://code.claude.com/docs/en/costs#analyze-your-usage-patterns)（`/insights` が読むセッションの数、トークン、報告の中身）
- [Claude Code の `.claude` ディレクトリ（Cleaned up automatically）](https://code.claude.com/docs/en/claude-directory#cleaned-up-automatically)（`cleanupPeriodDays` の既定30日と、消えるファイル）
- [openai/codex の `e1bf98a`](https://github.com/openai/codex/tree/e1bf98a10c839e1da5e8badc1921c2a9a4bedfbe/codex-rs)（上の表のソースの場所は `codex-rs/` からの相対）

## 出典

「同じ作業が3回以上ありそうなら、1回エージェントと一緒にやった結果を基にSKILLに落とす。システマティックに処理できるところは、スクリプトにして決定論的に処理する」という規則は、次の記事の「繰り返す雑務ほどエージェントにやらせよう」の節による

- NTT ドコモビジネス Engineers' Blog「JTC の エンジニアリングマネージャーは AI 時代を生き抜くことができるのか」（2026-12-08） https://engineers.ntt.com/entry/202612-adventcalender-day8/entry
