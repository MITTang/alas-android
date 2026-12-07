"""
ALAS 单任务命令行入口。

为什么需要它：
    alas.py 的 `__main__` 只跑 `loop()`，也就是空闲轮询调度器，没有命令行参数。
    官方 WebUI 的"启动"按钮本质上是让调度器去读 config 里的任务队列，
    而 pywebio 前端在当前环境下点击不可靠。
    这里直接调用 AzurLaneAutoScript.run(command)，跳过 GUI 直接把一个任务跑起来，
    APP 只需要执行 `python3.10 alas_cli.py <任务名>` 即可。

用法：
    python3.10 alas_cli.py reward
    python3.10 alas_cli.py commission
    python3.10 alas_cli.py list          # 列出可用任务名
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "deploy", "Termux"))
os.chdir(BASE)

import inflection  # noqa: E402

from alas import AzurLaneAutoScript  # noqa: E402

# 常见任务，按"日常一条龙"的执行先后排列。名字对应 alas.py 里的同名方法。
TASKS = [
    "reward",
    "commission",
    "tactical",
    "research",
    "dorm",
    "meowfficer",
    "guild",
    "exercise",
    "dailymission",
    "daily",
    "hard",
    "event",
    "event2",
    "event_a",
    "event_b",
    "event_c",
    "event_d",
    "event_sp",
    "main",
    "opsi_daily",
    "opsi_explore",
    "opsi_shop",
    "opsi_voucher",
    "opsi_obscure",
    "opsi_abyssal",
]


def list_tasks():
    print("可用任务：")
    for t in TASKS:
        print("  " + t)
    print("\n用法：python3.10 alas_cli.py <任务名>")


def main():
    if len(sys.argv) < 2:
        list_tasks()
        return 2

    task = sys.argv[1].strip()
    if task in ("list", "-l", "--list"):
        list_tasks()
        return 0

    if not hasattr(AzurLaneAutoScript, inflection.underscore(task)):
        print(f"未知任务：{task}")
        list_tasks()
        return 2

    print(f"[ALAS] 准备运行任务：{task}", flush=True)
    alas = AzurLaneAutoScript(config_name="alas")

    # 必须把配置绑定到具体任务，否则 config 停在默认的 Alas/General 块：
    # 那样 alas.event() 读到的 Campaign_Event 是「Alas」块里的主线（campaign_main / 某关），
    # 表现就是明明点了活动图，日志却去跑主线。
    command = inflection.camelize(task)
    try:
        alas.config.init_task(command)
    except Exception as e:
        print(f"[ALAS] 绑定任务 {command} 失败：{e}", flush=True)

    # 活动图开跑前先把「是哪张活动、打哪一关」打进日志。
    # PC 端 WebUI 的活动任务标题就是活动中文名（飓风与雾霭回廊），
    # 手机端原来只有一句 "Campaign run: event=event_20261022_cn" 这种英文原文，
    # 翻日志时根本对不上现在在打什么。
    if task.startswith("event"):
        try:
            sys.path.insert(0, os.path.join(BASE, "deploy", "Termux"))
            import alas_config  # noqa: E402
            cfg = alas_config.load()
            block = "Event2" if task == "event2" else "Event"
            ev = alas_config.safe_get(cfg, block + ".Campaign.Event") or ""
            stage = alas_config.safe_get(cfg, block + ".Campaign.Name") or ""
            print("[ALAS] 活动图：%s · %s  (%s)"
                  % (alas_config.event_name(ev), stage, ev), flush=True)
        except Exception as e:
            print(f"[ALAS] 读活动名失败：{e}", flush=True)

    # 先确保游戏在前台主界面。ALAS 跑任务时截图抓的是屏幕本身，
    # 如果游戏在后台、屏幕上是别的应用，截图内容和预期完全不符会直接失败。
    print("[ALAS] 先把游戏切到前台并回到主界面 ...", flush=True)
    ok = alas.run("goto_main")
    if not ok:
        print("[ALAS] goto_main 失败，任务中止", flush=True)
        return 1

    print(f"[ALAS] 开始执行任务 {task} ...", flush=True)
    ok = alas.run(inflection.underscore(task))
    print(f"[ALAS] 任务 {task} 结果：{'成功' if ok else '失败'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
