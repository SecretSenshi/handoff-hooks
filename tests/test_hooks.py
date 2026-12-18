"""hook を3つの道具(Claude Code・Codex・Antigravity)の入力の形で動かし、出力を確かめる。
install.py を仮のホームへ入れ・入れ直し・外して、他の設定が残ることも確かめる。

使い方: python tests/test_hooks.py(このリポジトリの hooks/ を使う。本物のホームには書かない)
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOKS = REPO / "hooks"
sys.path.insert(0, str(REPO))
import install  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f": {detail}"))
    if not cond:
        failures.append(name)


def run(script, payload, *args, env=None):
    p = subprocess.run(
        [sys.executable, str(HOOKS / script), *args],
        input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=30, env=env,
    )
    out = p.stdout.decode("ascii")  # ASCII のエスケープで出ていること(日本語がそのまま出ると cp932 で化ける)
    return p.returncode, (json.loads(out) if out.strip() else None)


def payload_for(tool, cwd, transcript=None, **extra):
    if tool == "agy":
        return {"workspacePaths": [str(cwd).replace("\\", "/")], "transcriptPath": transcript, "conversationId": "t", **extra}
    return {"cwd": str(cwd), "transcript_path": transcript, "session_id": "t", **extra}


def context_of(tool, out):
    if tool == "agy":
        return out["injectSteps"][0]["systemMessage"]["systemMessage"]
    return out["hookSpecificOutput"]["additionalContext"]


# 既定の一時フォルダは AppData の下(Windows)で、プロジェクトとみなさない決まりなので、このフォルダの中に作る。
with tempfile.TemporaryDirectory(dir=Path(__file__).parent, prefix="_tmp-") as tmp:
    tmp = Path(tmp)
    project = tmp / "project"
    (project / "handoff").mkdir(parents=True)
    (project / "handoff" / "ORCHESTRATOR-HANDOFF.md").write_text("x", encoding="utf-8")
    fresh = tmp / "fresh-project"
    (fresh / ".git").mkdir(parents=True)
    container = tmp / "container"
    (container / ".git").mkdir(parents=True)  # 入れ物に印があっても、配下はそれぞれ別のプロジェクト
    (container / "child" / "sub").mkdir(parents=True)
    small = tmp / "small.jsonl"
    small.write_bytes(b"{}\n")
    big = tmp / "big.jsonl"
    with open(big, "wb") as f:
        f.truncate(6 * 1024 * 1024)
    config = tmp / "config.json"
    config.write_text(json.dumps({"container_dirs": [str(container)], "long_session_mb": 5}), encoding="utf-8")
    env = dict(os.environ, HANDOFF_HOOKS_CONFIG=str(config))

    for tool in ("claude", "codex", "agy"):
        args = ["--tool", tool]
        rules = {"claude": "~/.claude/CLAUDE.md", "codex": "~/.codex/AGENTS.md", "agy": "~/.gemini/config/AGENTS.md"}[tool]

        rc, out = run("handoff_bootstrap.py", payload_for(tool, project / "handoff"), *args, env=env)
        ctx = context_of(tool, out) if out else ""
        check(f"{tool}: 起動時・引継ぎ書あり", rc == 0 and str(project) in ctx and "【現在地】" in ctx and rules in ctx, out)
        if tool != "agy":
            check(f"{tool}: hookEventName", out["hookSpecificOutput"]["hookEventName"] == "SessionStart", out)

        rc, out = run("handoff_bootstrap.py", payload_for(tool, fresh), *args, env=env)
        ctx = context_of(tool, out) if out else ""
        check(f"{tool}: 起動時・引継ぎ書なし", rc == 0 and "まだ引継ぎ書がありません" in ctx and str(fresh) in ctx, out)

        rc, out = run("handoff_bootstrap.py", payload_for(tool, container / "child" / "sub"), *args, env=env)
        ctx = context_of(tool, out) if out else ""
        check(f"{tool}: 入れ物の配下は入れ物へ寄せない", rc == 0 and str(container / "child" / "sub" / "handoff") in ctx, out)

        rc, out = run("handoff_bootstrap.py", payload_for(tool, Path.home()), *args, env=env)
        check(f"{tool}: ホームでは黙る", rc == 0 and out is None, out)

        rc, out = run("handoff_bootstrap.py", {}, *args, env=env)
        check(f"{tool}: 場所の無い入力では黙る", rc == 0 and out is None, out)

        extra = {"invocationNum": 0} if tool == "agy" else {"prompt": "x"}
        rc, out = run("session_age_hint.py", payload_for(tool, fresh, str(small), **extra), *args, env=env)
        check(f"{tool}: 短いセッションは黙る", rc == 0 and out is None, out)

        rc, out = run("session_age_hint.py", payload_for(tool, fresh, str(big), **extra), *args, env=env)
        ctx = context_of(tool, out) if out else ""
        check(f"{tool}: 長いセッションの通知", rc == 0 and "[長いセッション]" in ctx and rules in ctx, out)
        if tool != "agy":
            check(f"{tool}: 通知の hookEventName", out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit", out)
            rc, out = run("session_age_hint.py", payload_for(tool, fresh, str(big)), *args, "--user", env=env)
            check(f"{tool}: Stop はユーザーへの表示", rc == 0 and "systemMessage" in out, out)
        else:
            rc, out = run("session_age_hint.py", payload_for(tool, fresh, str(big), invocationNum=2), *args, env=env)
            check("agy: 同じターンの2回目以降は黙る", rc == 0 and out is None, out)

    # 無通信の通知(Claude Code の Stop を asyncRewake で)。待ち時間は短くして試す。
    idle_conf = tmp / "idle-config.json"
    idle_conf.write_text(json.dumps({"container_dirs": [], "idle_nudge_minutes": 0.05}), encoding="utf-8")
    ienv = dict(os.environ, HANDOFF_HOOKS_CONFIG=str(idle_conf), HANDOFF_HOOKS_STATE=str(tmp / "state"))

    def idle(mode, cwd, sid="s1", prompt=None, env=ienv):
        pl = {"cwd": str(cwd), "transcript_path": str(small), "session_id": sid}
        if prompt is not None:
            pl["prompt"] = prompt
        return subprocess.Popen([sys.executable, str(HOOKS / "idle_flush.py"), mode], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)

    def finish(proc, pl_cwd, sid="s1", prompt=None):
        pl = {"cwd": str(pl_cwd), "transcript_path": str(small), "session_id": sid}
        if prompt is not None:
            pl["prompt"] = prompt
        out, err = proc.communicate(json.dumps(pl).encode("utf-8"), timeout=60)
        return proc.returncode, out, err.decode("utf-8", "replace")

    def idle_run(mode, cwd, sid="s1", prompt=None, env=ienv):
        return finish(idle(mode, cwd, sid, prompt, env), cwd, sid, prompt)

    import time as _time
    t0 = _time.time()
    rc, out, err = idle_run("--stop", project)
    check("idle: 待って一度だけ起こす(終了コード 2)", rc == 2 and "[引継ぎの書き出し]" in err and str(project / "handoff") in err and out == b"", (rc, err))
    check("idle: 決めた時間だけ待つ", _time.time() - t0 >= 2.5, _time.time() - t0)
    t0 = _time.time()
    rc, _, err = idle_run("--stop", project)
    check("idle: 通知で起きたターンの終わりは繰り返さない", rc == 0 and err == "" and _time.time() - t0 < 2, (rc, err))
    rc, _, _ = idle_run("--prompt", project, prompt="[引継ぎの書き出し] ...")
    rc, _, err = idle_run("--stop", project)
    check("idle: 通知の文が発言として来ても戻さない", rc == 0 and err == "", (rc, err))
    rc, _, _ = idle_run("--prompt", project, prompt="next")
    check("idle: 発言の記録", rc == 0)
    waiting = idle("--stop", project)
    waiting.stdin.write(json.dumps({"cwd": str(project), "transcript_path": str(small), "session_id": "s1"}).encode("utf-8"))
    waiting.stdin.close()
    _time.sleep(0.5)
    idle_run("--prompt", project, prompt="hello")
    waiting.wait(timeout=60)
    check("idle: 待っている間に話しかけられたら起こさない", waiting.returncode == 0 and waiting.stderr.read() == b"", waiting.returncode)
    rc, _, err = idle_run("--stop", project)
    check("idle: 話しかけた後はまた一度起こす", rc == 2 and "[引継ぎの書き出し]" in err, (rc, err))
    t0 = _time.time()
    rc, _, err = idle_run("--stop", fresh, sid="s2")
    check("idle: 引継ぎ書の無いプロジェクトでは黙る", rc == 0 and err == "" and _time.time() - t0 < 2, (rc, err))
    rc, _, err = idle_run("--stop", Path.home(), sid="s3")
    check("idle: ホームでは黙る", rc == 0 and err == "", (rc, err))
    off_conf = tmp / "idle-off.json"
    off_conf.write_text(json.dumps({"idle_nudge_minutes": 0}), encoding="utf-8")
    rc, _, err = idle_run("--stop", project, sid="s4", env=dict(ienv, HANDOFF_HOOKS_CONFIG=str(off_conf)))
    check("idle: 0 なら止める", rc == 0 and err == "", (rc, err))

    # install.py を仮のホームで通す(Windows は USERPROFILE、それ以外は HOME がホーム)。
    home = tmp / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text(json.dumps({
        "theme": "dark",
        "hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": "python", "args": ["C:/old/.claude/hooks/handoff_bootstrap.py"]}]}],
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other-hook"}]}],
        },
    }, indent=2), encoding="utf-8")
    (home / ".codex").mkdir()
    (home / ".codex" / "AGENTS.md").write_text("自分の決まり\n", encoding="utf-8")
    (home / ".gemini" / "config").mkdir(parents=True)
    (home / ".gemini" / "config" / "hooks.json").write_text(json.dumps({"mine": {"Stop": []}, "claude-handoff-hooks": {}}), encoding="utf-8")
    henv = dict(os.environ, USERPROFILE=str(home), HOME=str(home))

    def inst(*a):
        p = subprocess.run([sys.executable, str(REPO / "install.py"), *a], capture_output=True, env=henv, timeout=60)
        return p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")

    rc, out = inst("--container-dir", str(container))
    check("install: 動く", rc == 0, out)
    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    starts = settings["hooks"]["SessionStart"]
    check("install: Claude の古い登録を入れ替える", len(starts) == 1 and ".handoff-hooks/hooks/handoff_bootstrap.py" in starts[0]["hooks"][0]["command"], starts)
    stops = [h for g in settings["hooks"]["Stop"] for h in g["hooks"]]
    check("install: Claude の無通信の通知は asyncRewake", any("idle_flush.py --stop" in h["command"] and h.get("asyncRewake") and h["timeout"] > 3600 for h in stops), stops)
    check("install: Codex・agy には入れない", "idle_flush" not in (home / ".codex" / "hooks.json").read_text(encoding="utf-8") if (home / ".codex" / "hooks.json").exists() else True)
    check("install: Claude の他の hook・設定は残る", settings["theme"] == "dark" and settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "other-hook", settings)
    agents = (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    check("install: Codex の決まりは他の文の後ろに区画", agents.startswith("自分の決まり\n") and install.BEGIN in agents and install.END in agents, agents[:200])
    codex_hooks = json.loads((home / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    check("install: Codex の hook", set(codex_hooks["hooks"]) == {"SessionStart", "UserPromptSubmit", "Stop"}, codex_hooks)
    agy_hooks = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
    check("install: agy の hook(古い名前は外し、他は残す)", set(agy_hooks) == {"mine", "handoff-hooks"}, agy_hooks)
    check("install: agy の決まり", install.BEGIN in (home / ".gemini" / "config" / "AGENTS.md").read_text(encoding="utf-8"))
    conf = json.loads((home / ".handoff-hooks" / "config.json").read_text(encoding="utf-8"))
    check("install: config.json に入れ物", str(container.resolve()) in conf["container_dirs"], conf)
    check("install: hook と雛形を写す", (home / ".handoff-hooks" / "hooks" / "handoff_paths.py").exists() and (home / ".handoff-hooks" / "templates" / "handoff" / "ORCHESTRATOR-HANDOFF.md").exists())
    check("install: 変える前の写しを残す", any(p.name.startswith("settings.json.bak-handoff-hooks-") for p in (home / ".claude").iterdir()))

    if os.name == "nt":
        # agy は Windows で登録したコマンドを `cmd /c <コマンド>` で動かす。文字列のまま渡して同じ形で試す。
        cmd = agy_hooks["handoff-hooks"]["SessionStart"][0]["command"]
        p = subprocess.run("cmd /c " + cmd, input=json.dumps(payload_for("agy", fresh)).encode(), capture_output=True, env=dict(env, **{"USERPROFILE": str(home)}), timeout=30)
        check("install: agy のコマンドが cmd /c で動く", p.returncode == 0 and b"injectSteps" in p.stdout, p.stderr[:300])

    rc, out = inst("--check")
    check("install: 2回目は変更なし", rc == 0 and "変更なし" in out, out)

    rc, out = inst("--uninstall")
    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    check("uninstall: Claude は自分の登録だけ外す", rc == 0 and "SessionStart" not in settings["hooks"] and "PreToolUse" in settings["hooks"], settings)
    agents = (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    check("uninstall: Codex の区画を外し、他の文は残す", agents == "自分の決まり\n", repr(agents))
    agy_hooks = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
    check("uninstall: agy は自分の hook だけ外す", set(agy_hooks) == {"mine"}, agy_hooks)

# 区画の入れ替え(古い名前の区画も入れ替える)
block = "## 引継ぎ書(handoff)\n\n- 新しい決まり\n"
old = "前書き\n\n<!-- claude-handoff-hooks:begin(古い説明) -->\n## 古い節\n<!-- claude-handoff-hooks:end -->\n\n後書き\n"
merged = install.merge_rules(old, block, "t")
check("rules: 古い名前の区画を入れ替える", "古い節" not in merged and "新しい決まり" in merged and "前書き" in merged and "後書き" in merged, merged)
check("rules: 2回目は変わらない", install.merge_rules(merged, block, "t") == merged)

print(f"\n{'失敗 ' + str(len(failures)) + ' 件' if failures else 'すべて通った'}")
sys.exit(1 if failures else 0)
