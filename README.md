# agentic-coding

コーディングエージェントを使った開発のナレッジ、スキル、設定テンプレートを蓄積するリポジトリ。

対象エージェントは Claude Code、OpenAI Codex、Google Gemini CLI / Antigravity、Cursor。

## 概要

このリポジトリは、ベンダーをまたいだエージェント駆動開発の再利用可能なナレッジを集める。

扱うのはルールファイル（[CLAUDE.md](https://code.claude.com/docs/en/memory) / [AGENTS.md](https://agents.md/) / GEMINI.md）、[Agent Skills](https://agentskills.io)（`SKILL.md`）、[コマンド](https://code.claude.com/docs/en/commands)、[フック](https://code.claude.com/docs/en/hooks)、[MCP サーバー](https://code.claude.com/docs/en/mcp)、[設定](https://code.claude.com/docs/en/settings)。

Skill は Markdown とディレクトリだけで構成するため、同じ Skill を Claude Code、Codex、Cursor、VS Code / GitHub Copilot、Gemini CLI で使い回せる。

## 構成

- **AGENTS.md** — メインのルールファイル（リポジトリ単位の指示。Claude Code、Codex などが読む）
- **docs/** — エージェント横断のナレッジ
  - `agentic-development-tooling.md` — AI駆動開発ツールの変化、各社に共通する設計と移植時の境界、開発者が担う検証
  - `agent-skills.md` — Agent Skills の仕様、段階的開示、各社の採用実態
  - `skill-reuse-and-portability.md` — Systemと公開Skillの分類、導入前の確認、CodexとClaude Codeへの移植
  - `skills-plugins-practice.md` — SkillとPluginの導入、呼び出し、外部認証、成果の検証
  - [claude-codex-skill-parity.md](docs/claude-codex-skill-parity.md) — Claude CodeとCodexで共有するSkillの呼び出し方針と置き場所の照合、検査スクリプト、提案書ワークフローの起動者とログの制限
  - `context-design.md` — Vibe Coding のためのコンテキスト設計、CLAUDE.md / Skills / MCP / Subagents の責務分離
  - `codex-project-configuration.md` — Codexのプロジェクト設定、信頼設定、AGENTS.mdの探索順序とサイズ上限
  - `codex-team-config.md` — チームで共有するCodexのRulesと設定の雛形、層の重なりと信頼の条件、Claude Codeとの対応
  - [codex-team-workflow.md](docs/codex-team-workflow.md) — チームの作業分担、品質ゲート、共有設定と強制条件の区別
  - [codex-workflow-automation.md](docs/codex-workflow-automation.md) — 定期処理の所有者と停止、CI調査の重複防止、指標と振り返り
  - `task-design.md` — エージェントへの依頼に必要な情報、タスクの分割、Plan modeとGoal modeの使い分け
  - `codex-execution-steering.md` — 実行中の追加指示、中断、委任できる検証環境の整え方
  - [mobile-rebuild-verification.md](docs/mobile-rebuild-verification.md) — モバイル再構築のCLI検証、worktree、実機の受け入れ
  - [codex-browser-and-store-review.md](docs/codex-browser-and-store-review.md) — コードと申請画面の照合、ブラウザのログイン状態と外部操作の確認
  - `codex-plan-mode.md` — Plan modeで調査、意図合わせ、実装方針のレビューを進める判断基準
  - `spec-driven-development.md` — AI協働開発のための仕様駆動ワークフロー、docs / .steering の使い分け
  - `spec-kit-practice.md` — Spec Kitで要求を具体化し、計画と検証を対応付ける方法
  - `ai-dlc-codex.md` — AI-DLCの旧ルール配置と現行Codex対応、仕様の正本の維持
  - `plugins-and-extension-points.md` — Skills / Subagents / Hooks / MCP の役割分担とプラグイン
  - `codex-plugins.md` — CodexのPlugin形式、カタログ、導入設定と既存Pluginの共有
  - `codex-skills-in-ci.md` — 共有SkillをCIへ渡す方法、Codex Actionの権限、生成と投稿の分離
  - `codex-review-security.md` — ローカルとGitHubのレビュー、Securityの提供形態と権限
  - `codex-connections-and-schedules.md` — AppsとMCPの権限、実行面、ローカルとクラウドの定期タスク
  - `design-skills.md` — frontend-design / theme-factory / canvas-design と転用できる設計哲学
  - `subagents.md` — サブエージェントのパターン
  - [parallel-agents.md](docs/parallel-agents.md) — 並列でエージェントを動かすときの3つの問題と対応、人に回す変更をパスと量で決める検査、並列の数を人が見る速さで決める見積もり
  - [claude-projects.md](docs/claude-projects.md) — Claude の Projects でクラウドのスレッドに届くリポジトリの設定と届かない設定、ほかの並列の機能との使い分け、費用と制約
  - `coding-agent-github-actions.md` — CI でのコーディングエージェント運用
  - `pr-review-bot-workflow.md` — PR レビュー bot
  - `security.md` — セキュリティガイドライン
  - `understanding-bottleneck.md` — エージェントが書く変更を人が理解するための解説の条件、クイズの役目と選択式の漏れ、安全
  - `issue-to-proposal-workflow.md` — Issue にラベルを貼ると、エージェントがコードを調べて提案書だけを PR にするワークフローと安全策
- **skills/** — 可搬な Agent Skills（`SKILL.md` + scripts / references / assets）
  - `knowledge-note/` — ナレッジノートを書く
  - `weekly-report/` — 週次の進捗報告を作る
  - `one-on-one-status/` — 1on1 シートに貼る、その週にやったことのまとめを作る
  - `analysis-report/` — データ分析の結果を、意思決定に使えるレポートにまとめる
  - `japanese-tech-writing/` — 日本語技術文書のライティング規範（出典 [k16shikano 氏の gist](https://gist.github.com/k16shikano/fd287c3133457c4fd8f5601d34aa817d)、Unlicense）
  - `context-audit/` — CLAUDE.md / AGENTS.md / Skills / MCP / Hooks / Subagents のコンテキスト監査
  - `agent-design-review/` — LLM エージェントのシステムを 5 観点 29 項目で点検し、根拠付きで本番投入の可否を出す設計レビュー。セキュリティは 9 カテゴリと攻撃のシナリオで深く見る
  - `ask-reasons/` — 決まりや判断の記録のうち、理由が抜けている行と推測のままの行を、本人に1件ずつ聞いて、本人の言葉で埋める
  - `spec-workflow/` — docs / .steering を使うスペック駆動開発ワークフロー
  - `brand-template/` — ブランド（配色・書体・トンマナ）を成果物に自動適用するガードレール型スキルのテンプレート
  - `slack-post/` — Slack 投稿文の作成・整形規範（プラットフォーム制約内蔵型）
  - `cognitive-rhythm-writing/` — 長文解説に読み進める推進力を持たせる認知リズム設計（出典 [k16shikano 氏の gist](https://gist.github.com/k16shikano/eb2929f13ed19c97188393d297be8432) の要旨を再構成。japanese-tech-writing と併用）
  - `explain-diff/` — コードの変更を背景 → 直感 → コードの順の解説文書にし、チャットの自由記述クイズで理解を確かめる（出典 [Geoffrey Litt の gist](https://gist.github.com/geoffreylitt/a29df1b5f9865506e8952488eac3d524) を日本語とチャットのクイズに合わせて再構成）
- **templates/** — リポジトリにコピーして使う雛形
  - [codex-team/](templates/codex-team/) — 共有設定、作業分担、コマンド制御の雛形
    - [automation-contract.md](templates/codex-team/automation-contract.md) / [retrospective.md](templates/codex-team/retrospective.md) — 定期実行の契約と、定義をそろえた週次振り返り
  - [task-design/feature-handoff.md](templates/task-design/feature-handoff.md) — 既存実装の調査結果を4要素の機能追加依頼へ引き継ぐ
  - [mobile-rebuild/acceptance-contract.md](templates/mobile-rebuild/acceptance-contract.md) — 1機能の再構築で残す動作、比較方法、受け入れの証拠
  - [mobile-rebuild/platform-port.md](templates/mobile-rebuild/platform-port.md) — 移植元の仕様抽出、参考実装、共通ロジックとOS固有UIの比較
  - `github-actions/` `github-issue/` — Issue から提案書の PR を作るワークフロー（Codex 版 / Claude Code 版）、プロンプト、Issue の雛形
- **tools/** — エージェントの作業を決まった規則で確かめる CLI
  - [trace-check/](tools/trace-check/) — セッションのログから、編集したのに最後の編集の後に検証のコマンドを流さずに終えたターンを数え、日付の前後で率を並べる
  - [repeat-scan/](tools/repeat-scan/) — Claude Code と Codex のログから、3回以上繰り返したのにスキルが使われなかった依頼を数える
  - [open-reasons/](tools/open-reasons/) — 決まりや判断の記録から、理由が抜けている行と推測のままの行を拾って一覧にする
- **.claude/** — Claude Code の設定と言語別ガイドライン
  - `commands/` — カスタムスラッシュコマンド
  - `skills/` — Claude Code の Skill
  - `hooks/` `mcp/` `settings/` — 設定テンプレート
  - `architecture/` — 共通のアーキテクチャパターン
  - `go/` `rust/` `typescript/` — 言語別のスタイル、ガイドライン、パターン

## エージェント間での Skill 可搬性

| エージェント | Skill 配置 | 呼び出し |
|---|---|---|
| Claude Code | `.claude/skills/` | 自動 / スラッシュコマンド |
| OpenAI Codex | `.agents/skills/` | 自動 / `/skills` / `$cmd` |
| VS Code / GitHub Copilot | `.github/skills/` | 自動検出 |
| Google Antigravity | `.agents/skills/` | 自動検出 |
| Cursor | `SKILL.md` を検出 | 自動 / スラッシュコマンド |

`SKILL.md` の本文はツール間で同一で、検出するディレクトリだけが異なる。詳細は `docs/agent-skills.md` を参照。

## コマンド

| コマンド | 説明 |
|---|---|
| `/review` | 現在のブランチの変更をレビューする |
| `/explain` | ファイル内のコードを説明する |
| `/test` | プロジェクトのテストを実行する |
| `/lint` | プロジェクトのリンターを実行する |
| `/format` | プロジェクトのコードを整形する |
| `/build` | プロジェクトをビルドする |
| `/status` | git の状態を表示する |

## スキル

| スキル | 説明 |
|---|---|
| `/refactor <target>` | 指定したコードをリファクタリングする |
| `/fix <issue>` | 報告された問題を修正する |
| `/doc <target>` | ドキュメントを生成する |
| `/add <feature>` | 新機能を追加する |
| `/search <term>` | コードベースを検索する |
| `/rename <old> <new>` | コードベース全体で名前を変更する |
| `/debug <issue>` | 問題をデバッグする |
| `/commit-message` | ステージした変更からコミットメッセージを生成する |
| `/diagram <target>` | ASCII 図を作成する |
| `/migrate <target>` | コードを新しいバージョン/フレームワークへ移行する |
| `/security <target>` | セキュリティ監査を行う |
| `/context-audit <target>` | コンテキスト設計を監査する |
| `/spec-workflow <target>` | 仕様駆動開発の要求・設計・タスクを作成する |

## 使い方

このリポジトリの内容をプロジェクトに適用すると、コーディングエージェントが一貫した規約に従ってコードを生成・レビューする。

可搬なスキルは、対応する任意のエージェントで再利用できる。
