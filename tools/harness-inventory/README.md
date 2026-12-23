# harness-inventory

リポジトリと利用者の設定を読み、コーディングエージェントのハーネスの部品を guide / sensor と computational / inferential の表に棚卸しする
指示ファイルの規則のうち、登録された決定的な sensor の名前が出るものの割合も出す
規則ごとに、いちばん新しい Why の日付と強調などの候補の語の種類を出し、ある日より前の Why しか無い規則を並べる
`--cloud` で、見つけた部品がクラウドのセッションに届くかを出す
Python 3.9以降の標準ライブラリだけで動く

## なぜ作ったか

エージェントはモデルとハーネスでできている
ハーネスはモデルの外の仕組みの全部で、ループ / 道具 / 文脈（AGENTS.md、CLAUDE.md、skill）/ 状態 / 壁と検査（permissions、sandbox、hook、CI、linter）に分かれる

Birgitta Böckeler 氏は、ハーネスの部品を2つの軸で分ける

| 軸 | 値 | 中身 |
|---|---|---|
| いつ効くか | guide | 行動の前に、行動を導く（feedforward） |
| | sensor | 行動の後に結果を確かめ、直させる（feedback） |
| 誰が判断するか | computational | 決定的な検査。テスト / linter / 型検査 |
| | inferential | LLM の判断。AI のコードレビュー / LLM as judge |

ハーネスエンジニアリングは、文章の規則で守らせて再発した失敗を、決定的な sensor に移す作業である
移したかどうかを確かめるには、規則と sensor を並べて見る必要がある

同じリポジトリの `tools/rule-loops` は、規則の文面が hook / CI / lint の語に触れるかを見る
ただし settings.json や hook の設定は読まない
「CI が緑になってから出す」のような手順の文も仕組みに数え、hook で止めている規則でも文面に書いていなければ数えない

この道具は逆に、設定の側から部品を数える
そのうえで、規則の本文か Why に、実際に登録された sensor の名前が出るかを見る

## 読むもの

| 部品 | プロジェクト（ROOT） | 利用者（`--user`） |
|---|---|---|
| 指示ファイル | `AGENTS.md` / `AGENTS.override.md` / `CLAUDE.md` / `CLAUDE.local.md` / `GEMINI.md`（6段下まで）/ `.claude/CLAUDE.md` / `.claude/rules/**/*.md` | `~/.claude/CLAUDE.md` / `~/.claude/rules/**/*.md` / `~/.codex/AGENTS.md` / `~/.codex/AGENTS.override.md` / `~/.gemini/GEMINI.md` |
| skill | `.claude/skills/*/SKILL.md` / `.agents/skills/*/SKILL.md` | 左に加えて `~/.codex/skills/*/SKILL.md` |
| コマンド | `.claude/commands/**/*.md` | 左に加えて `~/.codex/prompts/*.md` |
| サブエージェント | `.claude/agents/*.md` / `.codex/agents/*.toml` | 同じ |
| hook / permissions / sandbox / plugin | `.claude/settings.json` / `.claude/settings.local.json` | `~/.claude/settings.json` |
| Codex の設定 | `.codex/config.toml`（sandbox_mode / approval_policy / approvals_reviewer / mcp_servers）/ `.codex/hooks.json` / `.codex/rules/*.rules` | 同じ |
| MCP サーバー | `.mcp.json` | `~/.claude.json` の `mcpServers` |
| CI | `.github/workflows/*.yml` | — |
| linter と pre-commit | golangci-lint / ruff / eslint / prettier / biome / clippy / rustfmt / markdownlint / textlint / mypy / shellcheck / staticcheck の設定（6段下まで）、`pyproject.toml` の `[tool.ruff` と `[tool.mypy`、`.pre-commit-config.yaml` / lefthook / `.husky/` | — |

下の階層を読むときは、`.` で始まるディレクトリと `node_modules` / `vendor` / `dist` / `build` / `target` / `venv` / `coverage` / `__pycache__` / `fixtures` / `testdata` を飛ばす
同じファイルへのリンク（`~/.codex/AGENTS.md` が `~/.claude/CLAUDE.md` を指すなど）は、規則を1回だけ数える

## 2x2 の分け方

| 部品 | 区分 | 分けた理由 |
|---|---|---|
| 指示ファイル / rules / skill / コマンド / サブエージェント | guide / inferential | モデルが読んで行動を決める |
| 名前に review / verify / check / audit / judge / eval / qa などの語があるサブエージェント | sensor / inferential | 結果を LLM が確かめる役。名前の語だけで決めた目安 |
| SessionStart / UserPromptSubmit / SubagentStart / PreCompact / PostCompact / InstructionsLoaded などの hook | guide | 行動の前に文脈を足す |
| PreToolUse / PostToolUse / PostToolUseFailure / PermissionRequest / PermissionDenied / Stop / SubagentStop / TeammateIdle / TaskCreated / TaskCompleted / PostToolBatch / ConfigChange の hook | sensor | 道具の呼び出しか答えを見てから、止めるか直させる |
| Notification / StopFailure / SessionEnd / MessageDisplay の hook | 2x2 の外（知らせる） | 通知と記録で、行動を変えない |
| hook の型 | `command` / `http` / `mcp_tool` は computational、`prompt` / `agent` は inferential | Claude Code の hooks の説明で、LLM を使う型は prompt と agent |
| permissions の ask / deny、Codex の execpolicy の prompt / forbidden | sensor / computational | 道具の呼び出しを、実行の前に決まった規則で確かめる |
| `defaultMode` が `auto` | sensor / inferential | 別のモデル（分類器）が道具の呼び出しを確かめる |
| Codex の `approvals_reviewer` が `user` 以外 | sensor / inferential | 承認の判断をモデルに任せる設定として数える |
| permissions の allow、execpolicy の allow | 2x2 の外（検査を飛ばす許可） | 確認を出さずに通す |
| sandbox / MCP サーバー / plugin | 2x2 の外 | 壁と道具で、guide でも sensor でもない |
| `pull_request` / `pull_request_target` / `merge_group` で動く CI | sensor | PR の段階で結果を返す |
| それ以外の CI（push / 定期 / 手動 / ほかの workflow から呼ばれる） | 2x2 の外（PR で動かない CI） | デプロイや掃除のように、結果を確かめないものが多い |
| CI の中身 | `anthropics/claude-code-action` / `openai/codex-action` / `run-gemini-cli` / `claude -p` / `codex exec` / `gemini -p` があれば inferential、なければ computational | |
| linter と pre-commit | sensor / computational | 補足の欄に、CI / hook / pre-commit のどこに名前が出るかを書く |

## 規則と sensor の結び方

規則の単位と Why の取り方は `tools/rule-loops` と同じ（`rule_loops.py` を読み込んで使う）

次の名前を「登録された決定的な sensor」とする

| sensor | 名前 |
|---|---|
| sensor のイベントの、computational な hook | コマンドの中のスクリプトのファイル名（拡張子なし）と、`tools/` などでない親のディレクトリ名。スクリプトがなければ `npx` のパッケージ名か最初の語 |
| permissions の ask / deny | 括弧の中（`Bash(gh pr merge:*)` なら `gh pr merge`） |
| execpolicy の prompt / forbidden | `pattern` の先頭の文字列を空白でつないだもの（2語以上） |
| PR で動く computational な CI | workflow のファイル名（`lint.yml`） |
| linter と pre-commit | 道具の名前。linter は CI / hook / pre-commit のどこかに名前が出るものだけ |

規則の本文か Why に名前が出れば「名前が出る規則」に数える

- 大文字と小文字、`_` と `-` を区別しない
- 英数字と `-` の境界で区切る（`push-guard` は `push-guardian` に当たらない）
- 4文字より短い名前と、`hook` / `main` / `default` / `python3` のような一般の語は使わない
- 見出しの節の規則は、節の中の箇条書きの行を除いて読む。箇条書きと節で同じ名前を2回数えないため
- 複数のルートを渡したときは、全部のルートの sensor を合わせて結ぶ。利用者の設定とリポジトリを一緒に渡すと、その組み合わせで効くハーネスになる

名前が出ることは、その sensor がその規則の失敗を止めることを示さない
逆に、規則を止めている sensor でも、規則の文面にその名前がなければ数えない
規則の本文か Why に sensor の名前を書いておくと、規則と仕組みの対応を後から辿れ、この道具でも数えられる

## 規則の由来と強調などの候補

前のモデルの失敗に合わせて足した規則は、今のモデルでは費用を増やすだけのことがある
外すかどうかは、その規則がどのモデルのどの失敗を防いだか（由来）で決める
git にある指示ファイルは `git blame` で由来を辿れるが、利用者の `~/.claude/CLAUDE.md` のように git に無いファイルでは、日付付きの Why の行が唯一の由来になる
この節は、規則ごとに Why の日付と強調などの候補の語を並べ、由来を確かめる候補を絞る
外すかどうかは決めない。決め方は `skills/context-audit/references/model-fit.md` に書いた

規則ごとに次を出す

| 欄 | 決め方 |
|---|---|
| Why | 規則が自分の Why を持てば「あり」、節の Why だけなら「節」、どちらも無ければ「なし」。`tools/rule-loops` の `why_scope` と同じ |
| いちばん新しい Why の日付 | 規則の Why（「節」なら節の Why）から、年まで読める日付のいちばん新しいもの。日付の読み方は `tools/rule-loops` と同じで、年の無い `3/4` は年まで読めない日付とする |
| 年まで読める日付の無い Why がある | 日付の無い Why か、年の無い日付だけの Why が1つでもあるか |
| 候補の語 | 下の表の種類。規則の本文だけを読み、Why の中は読まない |

候補の語は次のとおり
種類の名前は、Anthropic の記事と監査の手順書の型（Boosters / Verification rituals / Reasoning scaffolds / Mis-calibrated sub-agents）に当てた

| 種類 | 拾う語 |
|---|---|
| 強調 | `必ず`（`必ずしも` は除く）/ `絶対に` / `厳守` / `【重要】` / `重要:` / `決して` / `いかなる場合も` / 全部が大文字の `MUST` / `NEVER` / `ALWAYS` / `CRITICAL` / `IMPORTANT` / `!!` |
| 検証の儀式 | `念のため` / `再確認` / `二重に確かめ`（確認 / チェック）/ `ダブルチェック` / `double-check` / `re-verify` / `verify twice` / `verify again` |
| 推論の足場 | `ステップごとに` / `一歩ずつ考え` / `段階的に考え` / `step by step` / `take a deep breath` |
| 委任の強制 | `必ず` / `常に` / `いつも` の後、40字以内の `に任せ` / `に委ね` / `に委任`（`へ` も）/ `always delegate` / `always hand` / `always spawn` / `fan out by default` |

- インラインのコード（`` `MUST` `` など）の中は読まない。太字の `**` は外して読む
- 小文字の `must` / `never` は普通の文にも出るので拾わない
- 英語の語（`double-check` など）は、英数字 / `_` / `-` との境界で区切る。全部が大文字の語は、英字との境界で区切る
- 「〜は禁止」のような否定形は拾わない。理由と一緒に書く制約で、強調の語ではない
- 節の規則は、節の中の箇条書きの行を除いて読む。同じ語を節と箇条書きで2回数えないため
- 出力は件数と、行の位置と、種類だけにする。規則の本文は出さない

`--before YYYY-MM-DD` を渡すと、その日より前の日付の Why しか無い規則を並べる

- 並べるのは、Why（「節」なら節の Why）がすべて年まで読める日付を持ち、そのいちばん新しい日付が渡した日より前（同じ日は含めない）の規則
- Why が無い規則と、年まで読める日付の無い Why がある規則は並べない。日付が分からない理由は、新しい理由かもしれないため
- 渡す日は、その指示ファイルを今読むモデルが出た日にする。モデルの公開日は提供元の文書で確かめる
- 並んだ規則は、外す候補ではなく、外す前に今のモデルで失敗が再現するかを確かめる候補である。Why が人の好みや業務の決まりを書いているなら、モデルが変わっても残す

## 確かめること

部品のうち、決定的に確かめられる誤りを出す
部品の数だけでは、組み合わせの穴は見えない
たとえばレビュー役のサブエージェントがファイルを書けると、確かめる役が自分で直してしまい、作る役と確かめる役が分かれない
skill も、数えるだけでは、外に出る操作の工程を誰が始められるかが分からない

| 出すもの | 根拠 |
|---|---|
| 道具のイベントの matcher が、英数字 / `_` / `-` / 空白 / `,` / `\|` 以外を含み、さらに空白 / 引用符 / `=` / `&` / `!` / `<` / `>` を含む（`tool == "Bash"` など） | Claude Code は、許された文字だけの matcher を名前の完全一致として、それ以外を正規表現として読む。道具の名前にこれらの文字は入らないので、どの道具にも一致しない |
| matcher を読まないイベント（Stop / UserPromptSubmit など）の matcher | 黙って無視される |
| 道具のイベント以外の hook の `if` | `if` は道具のイベントでしか読まれず、その hook は動かない |
| hook のスクリプトが見つからない | `$HOME` / `~` / `$CLAUDE_PROJECT_DIR` / プロジェクトの相対のパスを解いて確かめる。ほかの変数を含むものと、利用者の設定の相対のパスは「確かめられない」とする |
| skill のディレクトリに、`SKILL.md` の無い項目がある | skill は `<名前>/SKILL.md` の形でないと読まれない |
| プロジェクトか local の設定の `defaultMode` が `auto` / `bypassPermissions` | この2つは利用者の設定などでしか効かない |
| `disableAllHooks` が true / JSON として読めない設定 | |
| レビュー役のサブエージェント（`.claude/agents/*.md`）が、Edit / Write / NotebookEdit を使える | Claude Code は `tools` が無いとすべての道具を受け継ぐ。`disallowedTools` は `tools` より先に外し、指定子の付いた項目（`Edit(src/**)`）も道具ごと外す。綴りの違うキー（`allowed-tools` など）は黙って無視されるので、`tools` が無いのと同じに読む |
| Codex の custom agent のファイル（`.codex/agents/*.toml`）の `sandbox_mode` / `approval_policy` / `model_provider` / `mcp_servers` | Codex の説明では、これらは custom agent のファイルでは効かず、親のセッションの設定を受け継ぐ。レビュー役に `sandbox_mode = "read-only"` と書いても、読み取り専用にならない |
| skill（`.claude/skills/*/SKILL.md`）の本文に副作用のある操作（`git push` / `gh pr create` / `gh pr merge` / `gh release` / `terraform apply` / `kubectl apply` / `kubectl delete` / `npm publish` / 単語の `deploy`）があり、`disable-model-invocation: true` が無い | Claude Code は既定で、skill を利用者の `/name` でもモデルの判断でも起動する。`disable-model-invocation: true` があると、モデルは自分の判断では起動しない |
| skill に `disable-model-invocation: true` と `user-invocable: false` の両方がある | `user-invocable: false` の skill は、利用者が `/name` と打っても動かない。2つを合わせると、モデルの判断でも利用者の `/name` でも動かない |
| サブエージェントの定義（`.claude/agents/*.md`）に `name` があり、`description` が無いか空 | Claude Code の説明では、`name` があり `description` が無い定義は読み込まれず、debug のログに理由が書かれる。Claude は `description` を読んで委譲するかを決める |

skill の点検は次のように読む

- 読むのは、プロジェクトと利用者の `.claude/skills/*/SKILL.md`
- 本文は、1行目の `---` から次の `---` までの frontmatter を除いた残り。閉じる `---` が無ければ、本文は無いとする
- 真偽の値は、Claude Code の説明に合わせて `true` / `yes` / `on` / `1` と `false` / `no` / `off` / `0` を、大文字と小文字を問わずに読む。どれでもなければ既定の値（`disable-model-invocation` は false、`user-invocable` は true）とする
- 操作の語は、大文字と小文字を問わず、英数字 / `_` / `-` との境界で区切る（`deployment` と `deploy_config` は拾わない）。2語以上の操作は、語の間に空白かタブを1つ以上置いたもので、行をまたがない
- 集計として、skill の数 / 起動を人に残すもの（`disable-model-invocation: true`）/ 背景知識（`user-invocable: false`）の数を、「skill の起動」の節と `--json` の `skills` に出す

サブエージェントの定義は次のように数える

- 読むのは、プロジェクトと利用者の `.claude/agents/*.md`。`name` の無いファイルは、Claude Code が説明の文書として扱うので数えない
- `tools` は、値のあるものを「書いている」、キーが無いか値が空のものを「省いている」に数える。省くとすべての道具を受け継ぐが、意図して省くことも多いので「確かめること」には出さない
- `model` は、値を `haiku` / `sonnet` / `opus` / `inherit` / その他に分ける。完全なモデルの ID と、`fable` などほかの別名は、その他に入る
- 書く道具を使えるかは、レビュー役の点検と同じ関数で決める。`tools` が無ければすべての道具とし、そこから `disallowedTools` を引く
- 集計を、「サブエージェントの定義」の節と `--json` の `agents` に出す
- 2x2 と部品の表のサブエージェントの数は、`name` の無いファイルも数えるので、定義の数と合わないことがある

## クラウドのセッションに届くか

`--cloud` を渡すと、2x2 の表の代わりに、見つけた部品ごとの判定と根拠の URL を出す
届くかはセッションの種類で変わるので、判定を2列に分ける

| 列 | 指すもの |
|---|---|
| プロジェクトのスレッド | Claude の Projects が始めるクラウドのスレッド |
| リポジトリ1つのクラウドセッション | Projects の外で、1つのリポジトリで始めて後から足していない、Anthropic がホストする環境のセッション |

ほかの種類は列にしていない。複数のリポジトリのセッションは、`settings.json` から `enabledPlugins` と `extraKnownMarketplaces` だけを読む
Claude Tag / PR Steward / Approvals の分類器のセッションは、読む範囲がさらに狭い。手元の `~/.claude` の設定は、どの種類にも届かない

- 判定は「届く」「届かない」「公式文書に記載なし」の3つ。判定の表と確かめた日は `cloud_reach.py` の1か所に置く。公式文書を読み直したら、両方を一緒に直す
- 届かない部品（どちらかの列が「届かない」）を先に並べ、その中では操作を止めうる hook を先頭に置く。Stop のように終わるのを引き止める hook は、その次に置く
- hook が操作を止めるかは、「判定できない」か「止めない」で出す。hook の中身は読まないので、「止める」とは出さない
- 「止めない」は、公式文書の表で止められないイベントの hook、`async` / `asyncRewake` の hook、PermissionRequest の prompt / agent の hook
- `env` は変数の数だけを出し、名前と値は出さない
- Codex と Gemini CLI の設定、CI、linter は Claude Code の設定でないので判定せず、件数だけを出す
- `--json` では `cloud` の `checked` / `items` / `skipped` に出す。`--cloud` が無ければ `cloud` は出ない

fixture の表の先頭は次のとおり

```text
| 部品 | 場所 | 件数 | プロジェクトのスレッド | リポジトリ1つのクラウドセッション | 操作を止める hook か | 条件と根拠 |
|---|---|---|---|---|---|---|
| hook PreToolUse「secret_guard」 | tools/harness-inventory/fixtures/repo/.claude/settings.json | 1本 | 届かない | 届く | 判定できない（PreToolUse は止められるイベントだが、hook の中身は読まない） | セッションの途中でリポジトリを足すと届かない[1][2] |
| hook Stop「missing-check」 | ~/.claude/settings.json | 1本 | 届かない | 届かない | 判定できない（Stop は終わるのを引き止められるイベントだが、hook の中身は読まない） | 手元のマシンに残る[3][2] |
```

届く範囲の説明と、届かない設定の代わりを置く場所は [docs/claude-projects.md](../../docs/claude-projects.md) にある

## 出力

fixture に流した出力の先頭は次のとおり
この後に「規則の由来と強調などの候補」「skill の起動」「サブエージェントの定義」の集計と、「確かめること」「部品」「hook」「許可と sandbox」の表が続く

```text
# harness-inventory

読んだルート2件（~ / tools/harness-inventory/fixtures/repo）

## guide / sensor と computational / inferential

| | computational（決定的な検査） | inferential（LLM の判断） |
|---|---|---|
| guide（行動の前に導く） | hook 1本 | 指示ファイル2件 / skill 2件 / コマンド1件 / サブエージェント1件 |
| sensor（行動と結果を確かめる） | execpolicy の prompt と forbidden 1件 / permissions の ask と deny 2件 / CI 1本 / linter（ruff）1件 / hook 3本 | auto モードの分類器1件 / 承認をモデルに任せる設定1件 / レビュー役のサブエージェント1件 / CI 1本 / hook 1本 |

2x2 の外の部品は 検査を飛ばす許可（allow）5件 / plugin 1件 / MCP サーバー2件 / sandbox 1件 / PR で動かない CI 1本 / 知らせる hook 1本

## 規則と決定的な sensor

規則7件（指示ファイル2件。数え方は tools/rule-loops と同じ）
登録された決定的な sensor の名前が、本文か Why に出る規則4件（57.1%）
文章では hook / CI / lint などに触れるが、登録された sensor の名前が出ない規則1件
再発した規則（Why の日付が2つ以上）3件のうち、sensor の名前が出るもの1件

| 場所 | 規則 | sensor |
|---|---|---|
| ~/.claude/CLAUDE.md:3 | Ask before gh pr merge. The execpolicy … | execpolicy の prompt「gh pr merge」 / permissions の ask「Bash(gh pr merge:*)」 |
| tools/harness-inventory/fixtures/repo/AGENTS.md:5 | Do not commit secrets. The secret-guard… | hook（PreToolUse）「secret_guard」 |
| tools/harness-inventory/fixtures/repo/AGENTS.md:10 | Lint | linter「ruff」 |
| tools/harness-inventory/fixtures/repo/AGENTS.md:18 | gh pr merge needs the user's approval e… | execpolicy の prompt「gh pr merge」 / permissions の ask「Bash(gh pr merge:*)」 |

### 再発していて、sensor の名前が出ない規則

- ~/.claude/CLAUDE.md:4「Write the title and the URL when you me…」
- tools/harness-inventory/fixtures/repo/AGENTS.md:7「Keep commit messages under 72 characters」
```

fixture に `--before 2025-06-01` を付けると、「規則の由来と強調などの候補」の節は次のようになる

```text
## 規則の由来と強調などの候補

自分の Why がある規則3件 / 節の Why だけがある規則0件 / Why が無い規則4件
Why のある規則のうち、どの Why にも年まで読める日付があるもの3件 / 年まで読める日付の無い Why があるもの0件
強調などの候補の語がある規則0件
候補の語は語の一致で拾った目安で、外すかどうかは由来で決める

### 2025-06-01 より前の日付の Why しか無い規則1件

| 場所 | Why | いちばん新しい Why の日付 | 候補の語 |
|---|---|---|---|
| tools/harness-inventory/fixtures/repo/AGENTS.md:5 | あり | 2025-05-06 | — |
```

候補の語がある規則があれば、同じ形の表を、集計の行のすぐ後に出す

hook の表には、コマンドごとに登録されたイベントを並べる
同じコマンドが多くのイベントに付いていれば、通知や記録の転送であることが多い
2x2 の数は hook の役割をイベントで決めるので、こうした転送も sensor の hook に数える

`--json` では、`quadrants`（2x2 の各欄）/ `outside` / `parts` / `hooks` / `permissions` / `instruction_files` / `rules` / `origins` / `skills` / `agents` / `sensors` / `unnamed_sensors` / `findings` を出す
`rules` の `backed_ratio` が、名前が出る規則の割合
`origins` の `rules` が規則ごとの `file` / `line` / `why_scope` / `newest_why_date` / `undated_why` / `candidates`、`before_only` が `--before` で並べた規則、`candidate_kinds` が候補の語の種類ごとの規則の数
`skills` の `total` / `user_only` / `background` が、`.claude/skills` の skill の数 / 起動を人に残すものの数 / 背景知識の数
`agents` の `total` / `tools_listed` / `tools_omitted` / `model_listed` / `models` / `writable` が、`.claude/agents` の定義の数 / `tools` を書いているもの / 省いているもの / `model` を書いているもの / `model` の値ごとの数（`haiku` / `sonnet` / `opus` / `inherit` / `other`）/ 書く道具を使えるものの数

## 使う

```bash
python3 tools/harness-inventory/harness_inventory.py .
python3 tools/harness-inventory/harness_inventory.py --user .
python3 tools/harness-inventory/harness_inventory.py --user
python3 tools/harness-inventory/harness_inventory.py --json --user . > harness.json
python3 tools/harness-inventory/harness_inventory.py --user --before 2026-01-01
python3 tools/harness-inventory/harness_inventory.py --cloud --user .
```

| 引数 | 動き |
|---|---|
| `ROOT` | リポジトリのルート。何個でも渡せる。ホームを渡すと利用者の設定として読む |
| `--user` | 利用者の設定（ホームの `.claude` / `.codex` など）も読む |
| `--home DIR` | ホームとして読むディレクトリ。既定は利用者のホーム |
| `--json` | JSON で出す |
| `--before YYYY-MM-DD` | その日より前の日付の Why しか無い規則を並べる |
| `--cloud` | クラウドのセッションに届くかを部品ごとに出す |

終了コードは0
読めないディレクトリを渡したとき、ROOT も `--user` も無いとき、`--before` の日付が `YYYY-MM-DD` の形でないか無い日のときだけ2

## テスト

```bash
python3 -m unittest discover -s tools/harness-inventory
```

fixture は合成のリポジトリとホームで、実在の組織や人の情報と、本物の鍵は含まない
46件のテストが Python 3.9.6と3.15.0で通り、ruff check と ruff format で確かめた

次のように実装を壊すと、テストが落ちることも確かめた
壊した実装は、リポジトリの外の複製で試した

| 壊したところ | 落ちたテスト |
|---|---|
| 式の形の matcher を見逃す | matcher の誤り |
| Stop を sensor のイベントから外す | イベントと型 / fixture の2x2 / 2x2 の外 |
| agent の型を LLM に数えない | イベントと型 |
| push の CI を PR の CI に数える | fixture の2x2 / 2x2 の外 / 起動の条件 / PR の CI だけを sensor にする |
| どこからも呼ばれない linter も sensor にする | linter は呼ばれるものだけ |
| 節の規則が箇条書きの行も読む | 節の規則は箇条書きを数えない |
| `_` と `-` を同じに読まない | 名前と規則 / fixture の規則 / スクリプトの名前 / JSON と Markdown |
| 名前の境界を外す | 名前と規則 |
| `$CLAUDE_PROJECT_DIR` を解かない | スクリプトの名前 |
| 存在するほうのスクリプトを選ばない | スクリプトの名前 |
| リンクの指示ファイルを2回読む | リンクの指示ファイル |
| `fixtures` を読み飛ばさない | 読み飛ばすディレクトリ |
| 導くイベントの hook も sensor の名前にする | sensor のイベントの hook だけ |
| permissions の `:*` を外さない | permissions の名前 / fixture の規則 |
| config.toml の複数行の配列を読み飛ばさない | config.toml |
| `.rules` のコメントの行を読む | execpolicy |
| `SKILL.md` の無い項目も skill に数える | fixture の2x2 / SKILL.md の無い項目 |
| `tools` の無いレビュー役を書けないと見る | 書けるレビュー役 / 定義の tools の集計 / 定義の数の集計 |
| `disallowedTools` を読まない | 書けるレビュー役 / 定義の tools の集計 |
| `Edit(src/**)` の指定子を外さずに道具の名前と比べる | 書けるレビュー役 |
| YAML のブロックの配列 / 1行の配列を読まない | 書けるレビュー役 |
| frontmatter の終わりの `---` で止まらない | 書けるレビュー役 |
| レビュー役でないサブエージェントも点検する | 書けるレビュー役 / 定義の description の点検 |
| ディレクトリや切れたリンクのサブエージェントも読む | 読めないサブエージェント |
| custom agent の効かないキーから `sandbox_mode` を外す | custom agent の効かないキー |
| custom agent のファイルを config.toml と同じ読み方でなく、行の正規表現で読む | custom agent の効かないキー |
| `mcp_servers` の表を見ない | custom agent の効かないキー |
| `disable-model-invocation: true` の skill も、副作用の操作で出す | skill の起動の点検 |
| `disable-model-invocation` のキーがあれば、値を見ずに true とする | skill の起動の点検 / skill の数の集計 |
| 真の値を `true` だけにする | skill の起動の点検 / skill の数の集計 |
| 偽の値を `false` だけにする | skill の数の集計 |
| frontmatter も本文として読む | skill の起動の点検 |
| 操作の語の境界を外す | skill の起動の点検 |
| 操作の語の間に改行も許す | skill の起動の点検 |
| 大文字と小文字を区別する | skill の起動の点検 |
| 両方のキーがある skill を出さない | skill の起動の点検 |
| `user-invocable` を逆に読む | skill の起動の点検 / fixture の skill |
| `.agents/skills` と `.codex/skills` の skill も点検する | skill の数の集計 |
| 集計で最初のルートを落とす | skill の数の集計 / fixture の skill |
| 操作を一覧の逆の順に並べる | skill の起動の点検 |
| テキストの出力に「skill の起動」の節を出さない | fixture の skill |
| 値の空の `tools` を、書いているに数える | 定義の tools の集計 |
| 書けるかを `tools` の有無だけで決め、`disallowedTools` と `tools` の中身を見ない | 定義の tools の集計 |
| `tools` の無い定義を書けないと見る | 定義の tools の集計 / 定義の数の集計 |
| 空の文字列の `model` も、書いているに数える | 定義の model の集計 |
| `inherit` を別名から外す | 定義の model の集計 / 定義の数の集計 |
| 空の文字列の `description` を見逃す | 定義の description の点検 |
| `description` のキーがあれば、値が空でも有るとする | 定義の description の点検 |
| `name` の無いファイルも定義に数えて点検する | 定義の description の点検 |
| レビュー役の定義だけを数えて点検する | 定義の tools / model / description / 数の集計 / fixture の定義 |
| 定義の集計で最初のルートを落とす | 定義の数の集計 / 定義の model の集計 |
| テキストの出力に「サブエージェントの定義」の節を出さない | 定義の model の集計 / fixture の定義 |
| model の「その他」を `other` のまま出す | 定義の model の集計 |
| `--before` の日と同じ日の Why も並べる | `--before` の並べ方 |
| 1つの Why の中で古いほうの日付を取る | `--before` の並べ方 / fixture の由来 / いちばん新しい Why の日付 |
| Why をまたいで古いほうの日付を取る | いちばん新しい Why の日付 |
| 年の無い日付も、年まで読める日付と見る | いちばん新しい Why の日付 |
| 節の規則が箇条書きの行の候補の語も読む | 節の規則は箇条書きの候補の語を数えない |
| Why の中の候補の語も拾う | 候補の語 |
| 全部が大文字の語を、大文字と小文字を問わずに拾う | 候補の語 |
| インラインのコードを外さない | 候補の語 |
| 太字の `**` を外さない | 候補の語 |
| 日付の無い Why がある規則も `--before` で並べる | `--before` の並べ方 |
| 節の Why を受け継がない | `--before` の並べ方 / いちばん新しい Why の日付 |
| `必ずしも` も拾う | 候補の語 |
| 理由と一緒に書く `禁止` も強調に数える | 候補の語 |
| 委任の強制の語を見ない | 候補の語 |
| 由来の出力に規則の見出しの欄を足す | 由来の出力は位置と種類だけ |
| `--before` の日付の形を確かめない | `--before` の日付の形（3.15.0で落ちた。3.9.6の `date.fromisoformat` は `20250601` を受けないので、壊しても通る） |
| hook / ask と deny / `env` / `.mcp.json` のどれかを、プロジェクトのスレッドにも届くとする | 部品ごとの判定（hook は fixture の並びも） |
| allow を、リポジトリ1つのクラウドセッションに届くとする | 部品ごとの判定 |
| 利用者の設定を届くとする | 部品ごとの判定 / fixture の並び |
| `AGENTS.md` を届くとする | 部品ごとの判定 |
| `settings.local.json` を `settings.json` と同じに扱う | 部品ごとの判定 |
| 判定の表に無い `settings.json` の設定を hook と同じに扱う | 部品ごとの判定 |
| 下の階層の `CLAUDE.md` を直下と同じに扱う | 部品ごとの判定 |
| Codex の利用者の設定も判定する | 部品ごとの判定 |
| `env` の変数を読まない | 部品ごとの判定 |
| 止められるイベントの hook を「止めない」とする | 止めうる hook / fixture の並び |
| `async` を見ない / PermissionRequest の prompt を見ない | 止めうる hook |
| PostToolUse を止められないイベントから外す | 止めうる hook / fixture の並び |
| 止めうる hook を先頭に並べない / Stop の hook を PreToolUse と同じ順位にする | fixture の並び |
| `--cloud` が無くても `cloud` を出す | `--cloud` を渡したときだけ |

## 限界

- 規則と sensor は名前でしか結ばない。名前が出ても、その sensor がその規則を止めるとは限らない（ビルドの workflow の場所を説明しただけの規則も数える）
- hook の中身は読まない。sensor のイベントに付いた hook が、検査をしているか、記録を転送しているだけかは分からない
- `--cloud` は公式文書の記述を当てるだけで、クラウドで動かしては確かめない。文書が変わっても、`cloud_reach.py` を直すまで判定は変わらない
- `--cloud` は、ファイルが commit されているかを見ない。self-hosted の環境での違いも出さない
- skill とサブエージェントの frontmatter に書いた hook は読まない
- plugin の中の hook と skill、managed の設定、`~/.claude.json` のプロジェクトごとの MCP サーバー、Codex の profile ごとの設定、メモリのディレクトリは読まない
- config.toml は、最上位の1行の値と表の見出しだけを読む。値の中の括弧の数で複数行の配列を飛ばすので、文字列の中に括弧があると読み違える
- CI の起動の条件と中身は、YAML を解かずに行の形で読む。`npm run lint` のように別のファイルを通して linter を呼ぶ CI は、「名前が出ない」になる
- レビュー役のサブエージェントは名前の語だけで決める。2x2 の数と書く道具の点検を合わせるため、レビュー役かを決めるときは description を読まない。`eval` のような語は、レビューでない役の名前にも入る
- Bash と MCP の道具は、書く道具に数えない。Bash でもファイルは書けるが、テストを流すレビュー役には要ることが多い
- `permissionMode: plan` は、書けない設定として扱わない。親のセッションが bypassPermissions / acceptEdits / auto のとき、サブエージェントの permissionMode は無視される
- サブエージェントと skill の frontmatter は YAML を解かずに、最上位のキーの1行の値とブロックの配列だけを読む。値の後のコメント（`Edit # 理由` / `true # 理由`）と、複数行にまたがる `[ ]` の配列は読み違える。サブエージェントでは書ける道具を見落とし、skill では真偽の値を既定の値として読む
- Codex のレビュー役が書けるかは、親のセッションの sandbox で決まり、ファイルからは分からない。ファイルに書いた効かないキーだけを出す
- skill の副作用の操作は、`SKILL.md` の本文に一覧の語があるかだけで決める。skill が呼ぶスクリプトや参照するファイルの中、「PR を作る」「デプロイする」のような和文、一覧に無いコマンド（`gh pr create` と書かずに PR を作る手順など）、MCP の道具での書き込みは拾わない
- 否定の行（「`git push` は禁止」）も拾う。「しない」「禁止」を含む行を除くと、「確認しないで `git push` する」のような行を落とすので、否定を見分ける工夫は入れていない
- 単語の `deploy` は、`kubectl get deploy` のような読むだけのコマンドや、説明の文の deploy も拾う。`gh release` も、`gh release view` のような読むだけのコマンドを拾う。手元の利用者の設定では、拾った4件がどれも説明の文か読むだけのコマンドの deploy だった
- skill の起動の点検は `.claude/skills` だけを読む。`disable-model-invocation` と `user-invocable` は Claude Code の frontmatter のキーなので、`.agents/skills` と `~/.codex/skills` の skill は点検しない
- サブディレクトリの `.claude/skills`、`--add-dir` で足したディレクトリ、claude.ai から同期した skill（`~/.claude/skills/synced/` の下）は読まない。skill の `allowed-tools` も読まない
- サブエージェントの定義の本文が、親に返す内容を定めているかは点検しない。返す形を決める決まった語が無く、語の一覧では決められないため
- サブエージェントの定義は `.claude/agents` の直下の `*.md` だけを読む。Claude Code の説明では、下のディレクトリの定義も読まれる
- `description:` の次の行から字下げして値を書く形（YAML の複数行の plain scalar）は、値が空と読み、「description が無い」と誤って出す。`>` や `|` で始める形は読み違えない
- `name` が `-` で始まる / `:` を含む / 256文字を超えるなど、Claude Code が定義を読み飛ばすほかの条件は点検しない
- 節の Why は、節の中の Why を持たないすべての箇条書きに当てる。節の Why が1つの規則のことしか書いていなくても、ほかの規則の日付になる。手元の利用者の設定では、規則322件のうち91件が節の Why だけを持ち、`--before 2026-11-01` で並んだ75件のうち51件が節の Why によるものだった
- 候補の語は語の一致で拾う。「必ず」は和文では条件の普通の書き方でもあり、拾った語が強調として働いているかは決めない。一覧に無い言い回し（「よく確かめてから」など）と、固定の手順 / 狭い道具 / 時間を見せないといった、語では拾えない型は拾わない
- Why の日付は、Why を書いた日でなく、Why に書いた出来事の日として読む。Why に古い出来事を後から書き足した場合も、その出来事の日になる

## 確かめていないこと

- 名前が出る規則が、実際にその sensor で止まる規則かの正しさ。正解を付けたデータで、適合率と再現率を測っていない
- Codex の `approvals_reviewer` の値の一覧。手元の設定の `auto_review` だけを見た
- Gemini CLI の設定（`.gemini/settings.json`）は読まない
- custom agent のファイルの `sandbox_mode` などが効かないことは、Codex の説明の文（2026-11-27に読んだ）で確かめた。Codex を動かしては確かめていない
- `disable-model-invocation: true` と `user-invocable: false` を合わせた動きは、Claude Code の skill の説明（2026-11-27に読んだ）の表の2つの行を組み合わせた読みで、説明には書かれていない。説明では `disable-model-invocation: true` のモデルの起動は「Not on its own」で、利用者のメッセージに `/name` が語として入るときは呼べる。`user-invocable: false` のときにこの経路が残るかは、Claude Code を動かして確かめていない
- Codex が skill の起動をどこで制御するかと、`.agents/skills` の skill に同じキーが効くかは確かめていない
- `name` があり `description` が無い定義を読み飛ばすことと、`name` の無いファイルを説明の文書として扱うことは、Claude Code のサブエージェントの説明の文（2026-11-27に読んだ）で確かめた。Claude Code を動かしては確かめていない
- `description` が空の文字列（`description: ""`）の定義を Claude Code が読み込むかは、説明に書かれていない。読み込まれないとは言い切らず、「委譲するかを決める手がかりが無い」と出す
- キーだけで値の無い `description:`（YAML の null）を、Claude Code が `description` の無い定義と同じに扱うかも、説明に書かれていない。この道具は無いものとして読み、「読み込まない」と出す
- 副作用の操作で拾った skill のうち、本当に外に出る操作をするものの割合（適合率）は、正解を付けたデータで測っていない
- このリポジトリと手元の利用者の設定で試した。ほかの形のリポジトリでの動きは確かめていない
- 候補の語で拾った規則のうち、外して今のモデルで結果が変わらないものの割合は測っていない。候補の語の一覧は、監査の手順書の Signals を和文に当てた目安で、手元の指示ファイルで数を見ただけである

## 参照資料

- Birgitta Böckeler「[Harness engineering for coding agent users](https://martinfowler.com/articles/harness-engineering.html)」（martinfowler.com、2026-04-02）
- Anthropic「[Unhobbling agent harnesses](https://claude.dev/blog/unhobbling-agent-harnesses/)」（2026-12-08）
- [Projects のスレッドが読むリポジトリの設定](https://code.claude.com/docs/en/claude-projects#what-threads-pick-up-from-your-repositories)、[クラウドのセッションに引き継がれる設定](https://code.claude.com/docs/en/cloud-environments#what-carries-over-from-your-setup)、[クラウドのセッションの settings](https://code.claude.com/docs/en/settings#settings-in-cloud-sessions)（2026-12-24に読んだ）
- [Claude Code の hooks](https://code.claude.com/docs/en/hooks)
- [Claude Code の permissions](https://code.claude.com/docs/en/permissions)
- [Claude Code のメモリと `.claude/rules/`](https://code.claude.com/docs/en/memory)
- [Claude Code のサブエージェント](https://code.claude.com/docs/en/sub-agents)
- [Claude Code の skill](https://code.claude.com/docs/en/skills)
- [Codex のサブエージェント](https://learn.chatgpt.com/docs/agent-configuration/subagents)（`developers.openai.com/codex/subagents` から転送される）
- [AGENTS.md](https://agents.md/)
