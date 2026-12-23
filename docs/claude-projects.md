---
title: "Projects で仕事をスレッドに分けるとき、リポジトリの設定のどれが届くか"
date: "2026-12-01"
source: "https://code.claude.com/docs/en/claude-projects"
tags: [claude-code, projects, cloud-sessions, remote-control, hooks, permissions, memory]
---

# Projects で仕事をスレッドに分けるとき、リポジトリの設定のどれが届くか

## TL;DR

Projects は、Claude が1本の会話で仕事を受け、スレッド（既定ではクラウドのセッション）に分けて並列に走らせ、報告を集める機能
クラウドのスレッドには、リポジトリの `CLAUDE.md` と `.claude/` の skills / agents / commands が届き、`.mcp.json` と `.claude/settings.json` の hooks / permission rules / `env` と、手元の Claude Code の設定は届かない
プロジェクトの外で、1つのリポジトリで始めたクラウドのセッションには、hooks と `.mcp.json` なども届く
hook で止めていた操作は、そのスレッドを自分のマシンで動かすか、GitHub の側の決まりに移す（後者はこのノートの判断）

## 仕組み

- プロジェクトは1本の長い会話で、Claude は Project coordinator として、送られた仕事をスレッドにするか、その場で答えるかを決める
- coordinator が見るのはスレッドが返す報告で、スレッドの途中の手順は見ない
- スレッドは、自分のコンテキストウィンドウを持つ別のセッションで、1つの仕事をして会話に報告を返す
- スレッドは既定ではクラウドのセッションで、頼めば Remote Control でつないだ自分のマシンのフォルダで動く
- クラウドのスレッドは、プロジェクトの指示 / プロジェクトのメモリ / リポジトリとファイル / claude.ai の connectors / cloud environment を持って始まり、自分のブランチで作業する

コードを変えたクラウドのスレッドは、既定のブランチから新しいブランチを切る
バグの修正のような具体的な変更なら、頼まなくても PR を開くことがある
開いた PR は、ほかの cloud session の設定によらず auto-fix を有効にして見張り、CI が落ちれば修正を push し、レビューのコメントに対応する

## リポジトリと手元の設定がスレッドに届くか

| 設定 | クラウドのスレッド | 自分のマシンのスレッド（Remote Control） |
|---|---|---|
| リポジトリの直下の `CLAUDE.md` / `.claude/CLAUDE.md` / `.claude/rules/` | 始めに読む。パスを指定した rules は始めには読まない | 個別の記載なし（※） |
| `AGENTS.md` | 公式文書に記載なし（2026-12-24に Projects / クラウドのセッション / cloud environments / settings のページを `AGENTS` で検索して0件）。[メモリのページ](https://code.claude.com/docs/en/memory#agents-md)は、`CLAUDE.md` が無ければ `AGENTS.md` を読むと書くが、クラウドのスレッドには触れない | 個別の記載なし（※） |
| `.claude/` の skills / agents / commands | 読む。2026-10-01より前に始まったスレッド、名前がドットで始まるリポジトリ（`.github` と `.permissions` を除く）を持ち2026-12-08より前に始まったスレッド、self-hosted の環境などでは読まない。古いスレッドは、新しいスレッドを始めれば読む | 個別の記載なし（※） |
| `.mcp.json` の MCP サーバー | 読まない。claude.ai の connectors を使う | その機械の MCP サーバーを使う |
| `.claude/settings.json` の hooks | 動かない | その機械の hooks が動く |
| `.claude/settings.json` の permission rules | 効かない。auto mode と、スレッドの中での承認に頼る | その機械の permission rules が効く |
| `.claude/settings.json` の `env` | 効かない。cloud environment で環境変数を設定する | 個別の記載なし（※） |
| 手元のユーザー設定（skills / plugins / MCP / hooks / 道具） | 届かない。skills と plugins は claude.ai のアカウントで有効にし、MCP は connectors、コマンドの道具は環境の setup script で入れる | その機械に入れたものを使う |
| プロジェクトの指示 | 新しいスレッドごとに送る（16,000字まで）。coordinator にも送る | 届く |
| プロジェクトのメモリ | 始めに索引の `MEMORY.md` を読み、ほかのファイルは要るときに開く | 読み込まない |

※ 公式文書の、自分のマシンでスレッドを動かす節は「その機械のファイル / 道具 / MCP サーバー / Claude Code の設定（hooks と permission rules を含む）で動く」とまとめて書く
このページの本文を `CLAUDE.md` / `env` で検索して当たった行は、どれもクラウドのスレッドについての行だった

プロジェクトの外のクラウドのセッションは、読む設定が違う
次の表は、Anthropic がホストする環境で、1つのリポジトリで始めて後から足していないセッションのもの（2026-12-24に読んだ [cloud environments](https://code.claude.com/docs/en/cloud-environments#what-carries-over-from-your-setup) と [settings](https://code.claude.com/docs/en/settings#settings-in-cloud-sessions) のページ）

| 設定 | プロジェクトのスレッド | リポジトリ1つのクラウドセッション |
|---|---|---|
| `.claude/settings.json` の hooks と、`ask` / `deny` の permission rules | 届かない | 届く |
| `.claude/settings.json` の `allow` の permission rules と `additionalDirectories` | 届かない | 届かない |
| `.claude/settings.json` の `env` | 届かない | 届く。proxy と TLS の変数は届かない |
| `.mcp.json` | 届かない | 届く |
| `.claude/settings.local.json` と手元のユーザー設定 | 届かない | 届かない |

複数のリポジトリで始めたセッションは、各リポジトリの `.claude/settings.json` から `enabledPlugins` と `extraKnownMarketplaces` だけを読み、hooks / permission rules / `env` は読まない
Claude Tag / PR Steward / Approvals の分類器のセッションは、読む範囲がさらに狭い

表の外の条件
- プロジェクトに足していないリポジトリは、スレッドが作業の途中で自分に足せる。足したリポジトリの `CLAUDE.md` は始めには無く、次のスレッドにも引き継がない
- Project settings で変えた指示 / リポジトリ / 環境は、新しいスレッドにだけ届く。走っているスレッドには届かない
- プロジェクトのメモリは、手元の Claude Code の auto memory とは別物で、同じ `MEMORY.md` という索引の名前を使う
- claude.ai の設定でメモリを切っていると、プロジェクトのメモリを読むことも書くこともできない

文脈の置き場所を分ける考え方は [context-design.md](context-design.md)、skills / hooks / MCP の役割は [plugins-and-extension-points.md](plugins-and-extension-points.md) にある

## 届かない設定の代わりを置く場所

公式文書が示す代わりは、次の3つ
- hooks と permission rules を使いたいなら、そのスレッドを自分のマシンで動かす
- permission rules の代わりに、auto mode と、スレッドの中で出る確認への応答に頼る。スレッドは使えるときは auto mode で動き、ほとんどの道具の呼び出しが確認なしに走る
- 決まりを、全部のスレッドが始めに受け取るプロジェクトの指示に書く

ここからはこのノートの判断
プロジェクトの指示も `CLAUDE.md` も、モデルが読んで判断に使う文で、モデルが取り違えたときにコマンドを止める仕組みではない
クラウドのスレッドで必ず止めたい操作は、スレッドの外にある GitHub の側に置く
- マージ → ブランチ保護か ruleset で、承認と必須のチェックが揃うまでマージできなくする
- force push / 既定のブランチへの直接の push → ruleset で禁止する
- テストと lint → CI の必須のチェックにする。スレッドは CI が落ちれば直しに戻る

### プロジェクトの指示に書くこと

公式文書が挙げる項目
- プロジェクトの目的
- 作業の場所（どのリポジトリか / どのブランチから始めるか / PR の名前の付け方）
- スレッドが終わったと言う前に、自分の仕事をどう確かめるか
- 要るものが無いときにどうするか
- 先に自分の了承が要ること

公式の例の要旨（英文を訳した）
- payments API の p95 レイテンシを200ms未満に保つことが目的で、計測 / クエリとキャッシュの修正 / それに伴う依存の更新を、1つのリポジトリで行う
- main からブランチを切り、スレッドごとにドラフトの PR を1本開く
- 終わったと言う前に `make test` と `make lint` を流し、結果の要約の行を最後のメッセージに貼る
- リポジトリ / secret / API / connector に届かなければ、最初のメッセージで何が無いかを書いて止まる。代わりのもの、モック、推測で埋めない
- マージ / force push / CI の設定の変更は、スレッドの中で自分に聞いてから行う

1つのリポジトリの決まり（ビルドのコマンドなど）は、そのリポジトリの `CLAUDE.md` に書く
スレッドを直したときは、その直しを覚えるよう Claude に言うと、プロジェクトのメモリに入り、後のクラウドのスレッドが読む

## ほかの機能との使い分け

公式文書は、並列に走らせることそのものはプロジェクトの目的ではなく、Claude がセッションを始めて追い、全部が同じ指示から始まることが違いだと書く

| 機能 | 合う仕事（公式文書の例） | 誰が始めて、いつ終わるか |
|---|---|---|
| プロジェクト | 1回のセッションより長く続き、タスクを生み続ける目標（多くのリポジトリに新しい lint の設定を入れる / 1つのサービスのバグを送り続ける / セッションに収まらない移行 / 契約書や問い合わせの書き出しのようなコード以外の資料） | Claude がスレッドを始めて追う。目標が続くかぎり続く |
| 1つの cloud session | 1回のセッションに収まる1つのタスク（不安定なログインのテストを直す） | 自分で始める |
| ローカルのセッション / agent view | 全部のタスクが自分のマシンを要る仕事（ローカルの DB / 端末のエミュレーター / VPN の内側の API）。ローカルのファイルだけで足りるなら、プロジェクトに上げる | 自分で1つずつ始めてタスクを渡す。agent view は複数のローカルのセッションを並べて追う画面 |
| scheduled task | 周りに会話の要らない、定期に繰り返す1つのタスク（毎週月曜に依存の報告を出す） | プロジェクトの中で頼むと、Claude がそのプロジェクトのスレッドとして動く cloud scheduled task を作る。外で作ったものは単独で動く |
| agent teams | 1つのタスクのために、1つのセッションが仲間のセッションを始める。自分のマシンでも cloud session の中でも動く | 元のセッションが始め、そのタスクとともに終わる |
| subagents | 1つのセッションの中の脇のタスクを、別のコンテキストウィンドウで行い、要約を返す。スレッドの中でも使える | 呼んだセッションが始め、要約を返して終わる |
| Claude Tag | 複数の人が Slack のチャンネルで仕事を渡し、一緒に舵を取る（Team / Enterprise） | チャンネルの誰でも渡せる。管理者がチャンネルに設定した接続を使う |

クラウドのスレッドは、それぞれのサンドボックスにリポジトリを clone して自分のブランチで作業するので、worktree は要らない
自分のマシンのスレッドで、2つのスレッドが同じフォルダで同時に動くと、互いの変更を上書きしうる
git のリポジトリなら、フォルダの設定の Worktree を有効にするか、`claude remote-control --spawn worktree` で始める

サブエージェントは [subagents.md](subagents.md)、`/loop` や scheduled tasks でループを回す種類は [loop-engineering.md](loop-engineering.md)、Codex でローカルとクラウドの定期タスクを分ける考え方は [codex-connections-and-schedules.md](codex-connections-and-schedules.md) にある

## 費用と制約

利用の上限
- 1つのセッションより早く、プランの利用の上限に達する。Pro のプランで特に早い
- 走っているスレッドは、それぞれが1つのセッションとしてプランを使う。coordinator も、スレッドの報告を読んで次を決めるのにトークンを使う
- PR を見張っているスレッドは、CI が落ちたときとレビューのコメントが来たときに起きて、またプランを使う。止めるには、そのスレッドに見張りをやめるよう頼む
- 上限で止まったスレッドは、既定では上限が戻ったときに自分で続き、次の利用の枠を使う。プロジェクト全体の設定（Project settings の General）で切れる
- 減らす方法として、公式文書は3つを挙げる。cache の寿命より長く止まっていたスレッドに続きを送らず新しいスレッドを始めさせる（止まっていたスレッドは会話の全部を読み直す）/ 小さいモデルか低い effort を選ぶ / 同時に走らせるスレッドを減らす

制約
- 会話で伝えたスレッドの数の上限などの好みは、Claude がプロジェクトのメモリに書いて守るもので、強制の設定ではない。文言どおりに全スレッドへ最初から当てたいなら、プロジェクトの指示に書く
- プロジェクトは1人の利用者のもので、ほかの人と共有できない。スレッドを別のプロジェクトへ移すことも、2つのプロジェクトを合わせることもできない
- クラウドのスレッドのサンドボックスはターンの間に止まり、続けるときに再開する。再開できないと新しい clone から続くので、コミットしていない変更が消えうる。長いタスクでは、途中の作業をコミットして push するよう頼む
- 使えるのは claude.ai/code / デスクトップのアプリ / モバイルのアプリで、ターミナルの CLI / VS Code / JetBrains / Amazon Bedrock / Google Cloud の Agent Platform / Microsoft Foundry では使えない
- コードは github.com にある必要があり、GitHub Enterprise Server / GitLab / Bitbucket は対象外
- HIPAA / Zero Data Retention / 顧客の管理する暗号鍵 / 一部の独自の保持期間を設定した組織などでは使えない

## 手元の実装との接続

このリポジトリの `.claude/settings.json` は、PreToolUse の hook を2つ登録する（中身は [.claude/hooks/README.md](../.claude/hooks/README.md)）
- leak-scan は、`git commit` の前に、追加した行の API キーやローカルのパスなどを止める
- [gh-confirm](../tools/gh-confirm/README.md) は、レビュー依頼とマージの前に確認を出す

このリポジトリをプロジェクトに足すと、クラウドのスレッドではこの2つが動かない
公開のリポジトリでは、ブランチを push した時点で中身が公開されるので、push の後に走る CI は leak-scan の代わりにならない
漏れを push の前に止めたい作業は、スレッドを自分のマシンで動かす
gh-confirm のマージの確認をブランチ保護の承認で代えられるかは、PR がどの名義で開かれるかによる（確かめていないことを参照）
レビュー依頼の確認を移す先は見つけていない

クラウドのスレッドで効かなくなる部品は、[harness-inventory](../tools/harness-inventory/README.md) の `--cloud` で、根拠の URL と一緒に並べられる
2026-12-01にこのリポジトリで `python3 tools/harness-inventory/harness_inventory.py .` を流すと、`.claude/settings.json` の hook 2本（leak-scan / gh-confirm）を決定的な sensor として数えた

このリポジトリは直下に `AGENTS.md` を置き、`CLAUDE.md` を置かない
Projects のページは `CLAUDE.md` 系だけを挙げるので、クラウドのスレッドがこのリポジトリの規則を読むかは分からない
公式文書は、最初に小さな仕事を1つ送り、終わったスレッドを開いて報告と作業を見るよう勧めている
その1本で、`AGENTS.md` にだけ書いた決まりにスレッドが従うかを見れば、読んだかの手がかりになる（この確かめ方はこのノートの案）

## 確かめていないこと

- クラウドのスレッドが `AGENTS.md` を読むか
- 自分のマシンのスレッドで、`CLAUDE.md` / `.claude/` の skills / agents / commands / `env` がどう読まれるか
- スレッドの push / PR の作成 / マージが、自分の GitHub アカウントと Claude GitHub App のどちらの名義で行われるか。ruleset の bypass の対象に入る名義なら、GitHub の側の決まりも止めない
- GitHub の secret scanning の push protection が、leak-scan の止めるものをどこまで覆うか
- 実際のプロジェクトでの動き。このノートは、公式文書の Projects のページの本文と、ほかの4ページの設定が届くかに関わる節を読んだだけで、図は読んでおらず、スレッドも走らせていない

## 出典

- Let Claude coordinate ongoing work with Projects（Claude Code Docs、2026-12-01に読んだ版）https://code.claude.com/docs/en/claude-projects
- 同じページの届く設定の節と、設定が届くかに関わる節だけを読んだ [cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web) / [cloud environments](https://code.claude.com/docs/en/cloud-environments) / [settings](https://code.claude.com/docs/en/settings) / [メモリ](https://code.claude.com/docs/en/memory) のページ（Claude Code Docs、2026-12-24に読んだ版）
- Claude Projects の Team / Enterprise でのベータの告知（2026-11-30）https://claude.com/resources/articles/claude-projects-beta-on-team-and-enterprise
