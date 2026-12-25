#!/usr/bin/env python3.10
# -*- coding: utf-8 -*-
"""
容器内：等碧蓝航线出现「ALAS 能直接接手的画面」，识别到就立刻返回，不再固定死等。

为什么要有这个脚本（2026-12-25）：
    c_prepare_game.sh 原来在「已横屏」之后固定 `sleep 25` 等游戏加载。
    逐帧实测（Redmi K40S，冷启动 force-stop 后重新 am start）：
        am start 后 ~1s 就横屏（只是窗口转了，画面还是黑屏 / 健康游戏忠告 / LOGO）
        ~14s 出「撒丁帝国」标题画面
        ~18s 出带 LOGIN_CHECK（PRESS TO START）的登录页 —— 从这一刻起 ALAS 就能接手
        （第二次冷启动更慢，~30s 才出登录页；热启动 / 游戏还在后台时 <1s 就能接手）
    所以固定 25 秒在热启动时白等 25 秒，冷启动又可能不够。

判据：和 ALAS 的 ui_get_current_page 用同一批模板、同一阈值 0.85（Button.match）。
    命中任意一个就认为「可以交给 ALAS」，不再等：
        LOGIN_CHECK         登录/标题页（PRESS TO START）—— 冷启动走这里
        page_main           主界面（MAIN_GOTO_FLEET）
        page_main_white     主界面白色主题（MAIN_GOTO_CAMPAIGN_WHITE）
        GOTO_MAIN           其它带右上角 HOME 按钮的页面
        LOGIN_ANNOUNCE / LOGIN_ANNOUNCE_2 / LOGIN_RETURN_SIGN   主界面登录弹窗
    一个都没命中就每 0.4 秒再截一张，直到超时（默认 45 秒）。
    超时也照常往下走（返回 0），和原来一样——不让启动卡死在这里。

    顺手把「截图是不是 1280x720」也校验了（原来 c_prepare_game.sh 的 [5/5] 那段），
    省掉再起一次 python 进程（容器里起一次 python 要 1.5s+）。

用法：python3.10 deploy/Termux/c_wait_game_ready.py [超时秒数]
退出码：0 = 就绪（或超时但截图尺寸对）；3 = 截图不是 1280x720
"""
import os
import subprocess
import sys
import time

TIMEOUT = float(sys.argv[1]) if len(sys.argv) > 1 else 45.0
ALAS_DIR = '/root/AzurLaneAutoScript'
SERIAL = '127.0.0.1:5555'
ADB = '/usr/bin/adb'

os.chdir(ALAS_DIR)
sys.path.insert(0, ALAS_DIR)

import cv2
import numpy as np

from module.handler.assets import (LOGIN_ANNOUNCE, LOGIN_ANNOUNCE_2, LOGIN_CHECK,
                                   LOGIN_RETURN_SIGN)
from module.ui.assets import GOTO_MAIN
from module.ui.page import page_main, page_main_white

# (标签, Button, offset)
# offset 用 (30, 30) 而不是默认的 30 —— 默认 30 展开是 (±3, ±30)：横向只允许偏 3 像素。
# 实测手机上 GOTO_MAIN 图标比模板 area(1230,17) 偏左 14px（在 1216,18），横向 ±3 直接漏判，
# 任务页/其它带 HOME 按钮的页面探针 45s 超时；ALAS 自己点 GOTO_MAIN 也是用 offset=(30, 30)。
CANDIDATES = [
    ('登录页(PRESS TO START)', LOGIN_CHECK, (30, 30)),
    ('主界面', page_main.check_button, (30, 30)),
    ('主界面(白)', page_main_white.check_button, (30, 30)),
    ('带 HOME 按钮的页面', GOTO_MAIN, (30, 30)),
    ('登录公告弹窗', LOGIN_ANNOUNCE, (30, 30)),
    ('登录公告弹窗2', LOGIN_ANNOUNCE_2, (30, 30)),
    ('回归签到', LOGIN_RETURN_SIGN, (30, 30)),
]


def grab():
    raw = subprocess.check_output(
        [ADB, '-s', SERIAL, 'exec-out', 'screencap', '-p'],
        stderr=subprocess.DEVNULL, timeout=15)
    if not raw:
        raise RuntimeError('screencap 返回空')
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f'screencap 解不出图片（{len(raw)} 字节）')
    return img


def heal_adb():
    """容器里的 adb server 属于启动它的那个 proot 会话：旧 ALAS 的会话一退出（被清理或自己退出），
    server 跟着没，后面 adb 客户端会另起一个但不认识 127.0.0.1:5555 → 所有截图 device not found。
    实测 2026-12-25 冷启动复测踩到：探针第 10 次起全挂。这里失败即重起 server + connect。"""
    for cmd in (['start-server'], ['connect', SERIAL]):
        try:
            subprocess.run([ADB] + cmd, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20)
        except Exception:
            pass


def main():
    # 预热模板：ALAS 的模板是 PIL 读的（RGB 通道序），截图是 cv2 的 BGR，
    # 直接拿去 match 会比真实分低一截（实测 0.95 掉到 0.75，会漏判），统一转成 BGR。
    for _, btn, _ in CANDIDATES:
        btn.ensure_template()
        if btn.image is not None and not btn.is_gif:
            btn.image = cv2.cvtColor(btn.image, cv2.COLOR_RGB2BGR)

    t0 = time.time()
    deadline = t0 + TIMEOUT
    attempt = 0
    hit = None
    img = None
    while True:
        attempt += 1
        try:
            img = grab()
        except Exception as e:  # adb 偶发失败不致命，重连后下一轮再试
            if attempt == 1 or attempt % 10 == 0:
                print(f'    截图失败（第 {attempt} 次），重连 adb：{e}', flush=True)
            heal_adb()
            img = None
        if img is not None:
            for label, btn, offset in CANDIDATES:
                try:
                    if btn.match(img, offset=offset, similarity=0.85):
                        hit = label
                        break
                except Exception:
                    pass
        if hit or time.time() >= deadline:
            break
        if attempt % 10 == 0:
            print(f'    …第 {attempt} 次探测（已等 {time.time() - t0:.1f}s）还没认出可接手画面', flush=True)
        time.sleep(0.4)

    el = time.time() - t0
    if hit:
        print(f'    画面已就绪：{hit}（第 {attempt} 次探测，用时 {el:.1f}s，没死等 {TIMEOUT:.0f}s）', flush=True)
    else:
        print(f'    等了 {el:.1f}s 没认出可接手画面（超时），照常往下走，交给 ALAS 自己识别', flush=True)

    if img is None:
        heal_adb()
        try:
            img = grab()
        except Exception as e:
            print(f'    !!! 截图失败：{e}', flush=True)
            return 3
    h, w = img.shape[:2]
    print('    截图 h,w =', (h, w))
    if (w, h) == (1280, 720):
        print('    OK：1280x720，正是 ALAS 要的尺寸', flush=True)
        return 0
    print('    !!! 不是 1280x720，实际', (w, h), flush=True)
    return 3


if __name__ == '__main__':
    sys.exit(main())
