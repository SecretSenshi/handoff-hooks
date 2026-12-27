"""SessionStart hook: そのプロジェクトの引継ぎ書の場所を伝える。無ければ作るよう伝える。

`--tool codex|agy` で入力と出力の形を切り替える(無ければ Claude Code)。
ファイルはこの hook では作らない: 起動しただけで作業しないフォルダ(調べものだけ等)に空の引継ぎ書を散らさないため、
最初に作業したターンでモデルが雛形から作る(全体の決まり「引継ぎ書」= rules/handoff.md)。
引継ぎ書が大きくなり過ぎていれば、棚卸し(rules/tidy.md)を新しいセッションで行うようユーザーに伝えさせる。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from handoff_paths import (  # noqa: E402
    TEMPLATE_DIR, TIDY_PATH, TOOLS, context_output, handoff_paths, load_config, max_chars, oversize, read_payload,
    tidy_request, tool_from_argv,
)

tool = tool_from_argv(sys.argv)
payload = read_payload(sys.stdin.buffer.read(), tool)
if payload is None:
    sys.exit(0)

config = load_config()
paths = handoff_paths(payload.get("cwd"), config)
if paths is None:
    sys.exit(0)
root, handoff, log = paths
rules = TOOLS[tool]["rules"]

if handoff.exists():
    note = (
        f"[引継ぎ書] このプロジェクト({root})の引継ぎ書は {handoff}、今月の経過ログは {log}。"
        "作業を始める前に、引継ぎ書の冒頭の【現在地】を読んでください。"
        f"作業(ファイルの変更・コマンド・調べもの)をしたターンでは、そのターンの中で両方に記録してください(決まりは {rules}「引継ぎ書」)。"
    )
    # 再開・圧縮の後の SessionStart では繰り返さない(同じセッションで既に伝えている)。
    count = oversize(handoff, config) if payload.get("source") not in ("resume", "compact") else 0
    if count:
        note += (
            f"\n[棚卸し] この引継ぎ書は約{count:,}文字あり、目安の{max_chars(config):,}文字を超えています。"
            "最初の返答で、棚卸しが必要なことをユーザーに伝え、棚卸しだけをする新しいセッションを勧めてください。"
            "新しいセッションを提案する道具があればそれで提案し、無ければ、新しいセッションでの最初の頼み方として次の1行を示してください: "
            f"「{tidy_request(handoff)}」"
            "ユーザーの依頼はそのまま進め、このセッションでは棚卸しを始めないでください。"
            f"ただし、依頼が棚卸しそのものなら、{TIDY_PATH} を読んでその手順で進めてください。"
            "ユーザーと話していない実行(下請け・定期実行)では、何もしなくてよい。"
        )
else:
    note = (
        f"[引継ぎ書] このプロジェクト({root})にはまだ引継ぎ書がありません。"
        f"最初に作業(ファイルの変更・コマンド・調べもの)をしたターンで、雛形 {TEMPLATE_DIR} から {handoff} と {log} を作り、"
        f"そのターンの記録を書いてください(ユーザーへの確認は要らない。決まりは {rules}「引継ぎ書」)。"
        "既に別の形の引継ぎ文書があれば、消さずに本体の【常設】からリンクしてください。"
    )
# ensure_ascii のまま出す: Windows の python の標準出力は cp932 などのことがあり、日本語をそのまま出すと化ける。
print(json.dumps(context_output(tool, "SessionStart", note)))
