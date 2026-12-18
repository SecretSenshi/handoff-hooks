"""無通信の通知(Claude Code 専用): ユーザーから一定時間連絡が無ければ、一度だけモデルを起こして引継ぎ書を書き足させる。

しばらく話しかけないでから戻ると、Claude Code は先に文脈を圧縮することがあり、引継ぎ書に書けていなかった細部が失われる。
その前に、まだ文脈が残っているうちに書き出させる。

  --stop    Stop hook(asyncRewake で登録: バックグラウンドで動き、終了コード 2 でモデルを起こし、stderr を渡す)。
            config.json の idle_nudge_minutes(既定 5。0 で止める)だけ待ち、その間にユーザーの発言も次のターンも無ければ、
            通知を stderr に出して終了コード 2 で終わる。
  --prompt  UserPromptSubmit hook。ユーザーが話しかけたことを記録し、待っている --stop を止め、通知を一度だけに戻す。

通知で起きたターンの終わりにも Stop が来るが、通知済みなのですぐ終わる。だから通知はユーザーが次に話しかけるまで1回だけ。
引継ぎ書がまだ無いプロジェクト(作業していないセッション)とプロジェクトでない場所では通知しない。
状態は ~/.handoff-hooks/state/<セッション>.json(7日より古い物は消す)。
"""
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from handoff_paths import BASE_DIR, handoff_paths, load_config, read_payload  # noqa: E402

MARK = "[引継ぎの書き出し]"
STATE_DIR = Path(os.environ.get("HANDOFF_HOOKS_STATE") or BASE_DIR / "state")
MAX_DELAY = 3600  # 秒。登録の timeout(config/claude.hooks.json)より短くしておく
POLL = 5  # 秒。この間隔で、ユーザーの発言や次のターンが来ていないか見る


def state_path(payload):
    key = str(payload.get("session_id") or payload.get("transcript_path") or "")
    if not key:
        return None
    safe = "".join(c for c in key if c.isalnum() or c in "-_")[:80] or hashlib.sha1(key.encode()).hexdigest()
    return STATE_DIR / f"{safe}.json"


def load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def cleanup():
    cutoff = time.time() - 7 * 86400
    try:
        for p in STATE_DIR.iterdir():
            if p.stat().st_mtime < cutoff:
                p.unlink()
    except OSError:
        pass


def on_prompt(payload, path):
    if MARK in str(payload.get("prompt", "")):
        return  # 通知そのものがユーザーの発言として届く形でも、通知済みを戻さない(繰り返さない)
    save(path, {"gen": uuid.uuid4().hex, "nudged": False})
    cleanup()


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
    state = load(path)
    if state.get("nudged"):
        return 0  # 通知で起きたターンの終わり。ユーザーが話しかけるまで繰り返さない
    gen = uuid.uuid4().hex
    save(path, {"gen": gen, "nudged": False})

    deadline = time.time() + min(minutes * 60, MAX_DELAY)
    while time.time() < deadline:
        time.sleep(max(0.0, min(POLL, deadline - time.time())))
        if load(path).get("gen") != gen:
            return 0  # ユーザーが話しかけたか、次のターンが終わった(後の --stop が引き継ぐ)
    state = load(path)
    if state.get("gen") != gen or state.get("nudged"):
        return 0
    save(path, {"gen": gen, "nudged": True})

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
