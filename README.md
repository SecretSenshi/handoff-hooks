# handoff-hooks

AI のコーディングエージェント(**Claude Code・Codex・Antigravity**)に、どのプロジェクトでも同じ形の「引継ぎ書」を書かせるための hook・雛形・決まりです。セッションが変わっても、モデルや道具を替えても、次の担当が `handoff/ORCHESTRATOR-HANDOFF.md` の【現在地】を読めば続きから始められます。

> **English summary**: Hooks, templates and global rules that make Claude Code, OpenAI Codex and Google Antigravity keep a per-project handoff document (`handoff/ORCHESTRATOR-HANDOFF.md` + monthly append-only log). On session start the agent is told where the handoff is (or to create it from the template on its first working turn); in long sessions it is reminded to update it. Messages and templates are in Japanese. Install with `python install.py`.

## 何をするか

- **起動時**: そのフォルダのプロジェクトに引継ぎ書があれば「【現在地】を読んでから始める」、無ければ「最初に作業したターンで雛形から作る」とモデルに伝えます(hook はファイルを作りません。調べものだけのフォルダに空の引継ぎ書を散らさないため)。
- **毎ターン**: 作業したターンの中で、本体の【現在地】と経過ログの両方へ記録させます(全体の決まり)。
- **無通信のとき(Claude Code だけ)**: ユーザーから一定時間(既定 5 分)連絡が無ければ、一度だけモデルを起こして、まだ書いていないことを引継ぎ書へ書き足させます。しばらくしてから話しかけると、Claude Code は先に文脈を圧縮することがあり、書けていなかった細部が消えるためです。ユーザーが次に話しかけるまで繰り返しません。
- **長いセッション**: 記録が一定の大きさ(既定 5MB)を超えたら、引継ぎ書を最新にさせ、別の作業なら新しいセッションを勧めさせます。
- **棚卸し**: 引継ぎ書の本体が一定の文字数(既定 3 万文字)を超えたら、棚卸しが必要なことをユーザーに伝え、棚卸しだけをする新しいセッションを勧めます。起動時にモデルから伝えさせ、Claude Code・Codex ではターンの終わりにも画面へ直接出します(1 セッションに 1 回)。hook が自動で削ることはありません。棚卸しは [rules/tidy.md](rules/tidy.md) の手順で、元の全文を `handoff/archive/` に残してから行います。

引継ぎ書の形:

```
<プロジェクト>/handoff/
  ORCHESTRATOR-HANDOFF.md     本体。冒頭の【現在地】に作業ごとの小見出し(状態・次の一手・ユーザー待ち・未確認・道具の場所)
  log/ORCH-LOG-YYYY-MM.md     経過ログ。1 ターン 1 項目で追記だけ
  archive/                    棚卸しの前の本体の写し(棚卸しをしたときだけ)
```

プロジェクトのフォルダは、起動したフォルダから上へたどって最初に `.git`・`CLAUDE.md`・`AGENTS.md`・`GEMINI.md`・`handoff/ORCHESTRATOR-HANDOFF.md` のどれかがあるフォルダです。ホーム・ダウンロード等・ドライブの直下では作りません。

## 入れ方

Python 3.8 以上が要ります。

```bash
git clone https://github.com/SecretSenshi/handoff-hooks.git
cd handoff-hooks
python tests/test_hooks.py      # 動作の確認(本物のホームには書かない)
python install.py --check       # 何が変わるかだけ見る
python install.py               # 入れる
```

### テストが文字コードで止まるとき

`tests/test_hooks.py` は、動かす環境の文字コードによっては、hook に問題が無くても止まります。日本語の Windows(cp932)では、`install: 2回目は変更なし` のところで `UnicodeEncodeError: 'cp932' codec can't encode character ...` になります。テストが `install.py` の日本語の表示を UTF-8 として読むためです。

**テストを動かすモデル(エージェント)へ**: このエラーが出たら hook の故障と判断せず、その環境に合わせて文字コードを変えてから、もう一度全件を通してください。

```bash
PYTHONUTF8=1 python tests/test_hooks.py
```

```powershell
$env:PYTHONUTF8 = '1'; python tests/test_hooks.py; Remove-Item Env:PYTHONUTF8
```

それでも止まる環境では、`tests/test_hooks.py` の `inst()` にある `decode("utf-8", "replace")` を、その環境の文字コードに変えてください。「すべて通った」と出れば完了です。hook そのものは ASCII と UTF-8 のバイトだけを出すので、この影響を受けません。

### 入れるときの注意

- 入れる先は、`~/.claude`・`~/.codex`・`~/.gemini` のうちあるものだけです(`--tools claude,codex,agy` で選べます)。
- 変えるファイルは、変える前に `<名前>.bak-handoff-hooks-<日時>` として同じフォルダに残します。他の hook・設定・指示の文は残します。
- **Codex は、新しい・変わった hook を許可するまで動かしません**(通知が出ないこともあります)。入れた後に、Codex アプリの「フックの確認」(設定 > Hooks)か、CLI の `/hooks` で許可してください。
- 外すとき: `python install.py --uninstall`(決まりの区画と hook の登録を外します。`~/.handoff-hooks` は残ります)。

## 入る場所

| | 全体の決まり(区画を足す) | hook の登録 | hook の入力 → 出力 |
|---|---|---|---|
| Claude Code | `~/.claude/CLAUDE.md` | `~/.claude/settings.json` | `cwd`・`transcript_path` → `hookSpecificOutput.additionalContext` |
| Codex | `~/.codex/AGENTS.md` | `~/.codex/hooks.json` | Claude Code と同じ形(要・許可) |
| Antigravity | `~/.gemini/config/AGENTS.md` | `~/.gemini/config/hooks.json` | `workspacePaths`・`transcriptPath` → `injectSteps[].systemMessage` |

hook・雛形・設定の実物は `~/.handoff-hooks/` の1組を3つの道具で共用します。

## 設定(`~/.handoff-hooks/config.json`)

```json
{
  "container_dirs": [],
  "long_session_mb": 5,
  "idle_nudge_minutes": 5,
  "handoff_max_chars": 30000
}
```

- `container_dirs`: 中にプロジェクトを並べて置くだけの「入れ物」のフォルダ。配下のフォルダはそれぞれ別のプロジェクトとして扱い、入れ物の引継ぎ書へ寄せません(入れ物そのもので起動したときだけ、入れ物を1つのプロジェクトとします)。`python install.py --container-dir D:\work` でも足せます。
- `long_session_mb`: 長いセッションの通知を出す記録の大きさ。
- `idle_nudge_minutes`: 無通信の通知までの分(小数可。最大 60。`0` で止める)。Claude Code が圧縮を始めるまでの時間は公開されていないので、短めにしてあります。
- `handoff_max_chars`: 棚卸しを勧める、引継ぎ書の本体の文字数(バイト数ではない)。`0` で止める。

## 中身

| ファイル | 役目 |
|---|---|
| `rules/handoff.md` | 全体の決まり「引継ぎ書」。各道具の全体の指示ファイルへ、目印の行で囲んだ区画として入る |
| `rules/tidy.md` | 棚卸しの手順。棚卸しを頼まれたモデルだけが読む |
| `hooks/handoff_paths.py` | プロジェクトのフォルダと引継ぎ書の場所の決め方。道具ごとの入力・出力の形の違い |
| `hooks/handoff_bootstrap.py` | 起動時(SessionStart)の案内。引継ぎ書が目安の文字数を超えていれば、棚卸しの案内も付ける |
| `hooks/session_age_hint.py` | 長いセッションの通知(Claude Code・Codex は UserPromptSubmit と Stop、Antigravity は PreInvocation の各ターン最初の1回)。Stop では、棚卸しが必要なこともユーザーに表示する |
| `hooks/idle_flush.py` | 無通信の通知(Claude Code だけ)。Stop に `asyncRewake` で登録し、裏で待って、ユーザーの発言も次のターンも無ければ終了コード 2 でモデルを起こす。UserPromptSubmit で発言を記録して待ちを止める。裏の作業の完了の知らせなど、ユーザーの発言でない入力では待ちだけを止め、通知済みの印は戻さない。状態は `~/.handoff-hooks/state/` |
| `templates/handoff/` | 本体と経過ログの雛形 |
| `config/*.hooks.json` | 各道具へ登録する hook(`{PYTHON}`・`{HOOKS}` は install.py が置き換える) |
| `install.py` | 入れる・確かめる・外す |
| `tests/test_hooks.py` | 3つの道具の入力の形で hook を動かし、仮のホームで install.py を通す |

## 注意

- 決まりと案内は日本語です。
- 無通信の通知は Claude Code の `asyncRewake`(バックグラウンドで動き、終了コード 2 で待機中のモデルを起こす hook)を使います。Codex・Antigravity には同じ仕組みが無いので入れていません。アプリを閉じている間は動きません。通知1回ごとに1ターン分の使用量がかかります。
- hook の出力は ASCII のエスケープ(`\uXXXX`)の JSON です。Windows の python の標準出力が cp932 などでも化けません。
- Antigravity は CLI(`agy`)で確かめています。アプリ版・IDE でも同じ `~/.gemini/config` を読むはずですが、確かめていません。
- プロジェクトの CLAUDE.md・AGENTS.md・GEMINI.md に引継ぎについての決まりがあれば、そちらが優先されるように書いてあります。

## License

MIT
