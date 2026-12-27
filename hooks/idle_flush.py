"""無通信の通知(Claude Code 専用): ユーザーから一定時間連絡が無ければ、一度だけモデルを起こして引継ぎ書を書き足させる。

しばらく話しかけないでから戻ると、Claude Code は先に文脈を圧縮することがあり、引継ぎ書に書けていなかった細部が失われる。
その前に、まだ文脈が残っているうちに書き出させる。

  --stop    Stop hook(asyncRewake で登録: バックグラウンドで動き、終了コード 2 でモデルを起こし、stderr を渡す)。
            config.json の idle_nudge_minutes(既定 5。0 で止める)だけ待ち、その間にユーザーの発言も次のターンも無ければ、
            通知を stderr に出して終了コード 2 で終わる。
  --prompt  UserPromptSubmit hook。ユーザーが話しかけたことを記録し、待っている --stop を止め、通知を一度だけに戻す。

通知で起きたターンの終わりにも Stop が来るが、通知済みなのですぐ終わる。だから通知はユーザーが次に話しかけるまで1回だけ。
UserPromptSubmit は、裏の作業の完了の知らせ・別のセッションからの連絡・定期実行など、ユーザーの発言でない入力でも呼ばれる。
入力の項目では見分けられないので文の先頭で見分け、発言でなければ待ちだけ止めて、通知済みは戻さない。
引継ぎ書がまだ無いプロジェクト(作業していないセッション)とプロジェクトでない場所では通知しない。
状態は ~/.handoff-hooks/state/<セッション>.json(7日より古い物は消す)。
"""
import os
import re
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from handoff_paths import cleanup_state, handoff_paths, load_config, load_state, read_payload, save_state, state_path  # noqa: E402

MARK = "[引継ぎの書き出し]"
MAX_DELAY = 3600  # 秒。登録の timeout(config/claude.hooks.json)より短くしておく
POLL = 5  # 秒。この間隔で、ユーザーの発言や次のターンが来ていないか見る

# ユーザーの発言でない入力の先頭(2026-12 に Claude Code の会話の記録で見た形)。知らない形は発言とみなす(通知が1回増えるだけ)。
AUTO_PREFIXES = (
    MARK,  # この通知そのもの
    "<task-notification", "<scheduled-task", "<side-sessions-event", "<ci-monitor-event",
    "<cross-session-message", "<agent-message", "Another Claude session sent a message", "[SYSTEM NOTIFICATION",
)
REMINDERS = re.compile(r"\A(?:\s*<system-reminder\b[^>]*>.*?</system-reminder[^>]*>)+", re.S)


def is_user_prompt(prompt):
    """ユーザーが話しかけた入力か。道具が発言の前に付ける <system-reminder> は飛ばして見る。"""
    text = REMINDERS.sub("", prompt).strip()
    if not text:
        return not prompt.strip()  # 前置きだけなら発言ではない。もともと空(画像だけ等)なら発言とみなす
    return not text.startswith(AUTO_PREFIXES)


def on_prompt(payload, path):
    nudged = False if is_user_prompt(str(payload.get("prompt") or "")) else bool(load_state(path).get("nudged"))
    save_state(path, {"gen": uuid.uuid4().hex, "nudged": nudged})
    cleanup_state()


def on_stop(payload, path, config):
    try:
        minutes = float(config.get("idle_nudge_minutes", 5))
    except (TypeError, ValueError):
        minutes = 5.0
    if minutes <= 0:
        return 0
    paths = handoff_paths(payload.get("cwd"), config)
    if paths is None or not paths[1].exists():
        return 0
    state = load_state(path)
    if state.get("nudged"):
        return 0  # 通知で起きたターンの終わり。ユーザーが話しかけるまで繰り返さない
    gen = uuid.uuid4().hex
    save_state(path, {"gen": gen, "nudged": False})

    deadline = time.time() + min(minutes * 60, MAX_DELAY)
    while time.time() < deadline:
        time.sleep(max(0.0, min(POLL, deadline - time.time())))
        if load_state(path).get("gen") != gen:
            return 0  # ユーザーが話しかけたか、次のターンが終わった(後の --stop が引き継ぐ)
    state = load_state(path)
    if state.get("gen") != gen or state.get("nudged"):
        return 0
    save_state(path, {"gen": gen, "nudged": True})

    _, handoff, log = paths
    shown = f"{minutes:g}"
    note = (
        f"{MARK} ユーザーから{shown}分以上連絡がありません。次にユーザーが話しかけたとき、このセッションの文脈は圧縮され、"
        "細部が失われるかもしれません。今のうちに、このセッションで分かったこと・決めたこと・途中の作業・次の一手・"
        f"ユーザー待ち・未確認の点のうち、引継ぎ書 {handoff} の【現在地】(自分の担当の小見出し)と経過ログ {log} に"
        "まだ書いていないものを書き足してください(決まりは ~/.claude/CLAUDE.md「引継ぎ書」。プロジェクトの決まりがあればそちらが優先)。"
        "すでに全部書いてあれば、ファイルは変えずに1行で終えてください。新しい作業は始めず、ユーザーへの質問もしないでください。"
        "この通知は、ユーザーが次に話しかけるまで繰り返しません。"
    )
    # 起こすときの文は stderr。Windows の標準エラーが cp932 でも化けないよう UTF-8 のバイトで出す。
    sys.stderr.buffer.write(note.encode("utf-8"))
    sys.stderr.flush()
    return 2


def main():
    payload = read_payload(sys.stdin.buffer.read(), "claude")
    if payload is None:
        return 0
    path = state_path(payload)
    if path is None:
        return 0
    if "--prompt" in sys.argv:
        on_prompt(payload, path)
        return 0
    if "--stop" in sys.argv:
        return on_stop(payload, path, load_config())
    return 0


if __name__ == "__main__":
    sys.exit(main())
