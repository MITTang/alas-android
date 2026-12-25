#!/bin/bash
# =============================================================================
#  容器内：确保分辨率 → 启动碧蓝航线 → 等它横屏 → 校验 ALAS 能拿到 1280x720
#
#  由 Termux 层的 start-game.sh 通过 _exec.sh 调起。
#  参数：$1 = 等待游戏进入可截图状态的秒数（默认 20）
#
#  分辨率策略（已实测）：
#    系统 wm size = 720x1280（竖屏基准，重启由 Settings.Global 恢复）
#    → 桌面按 720x1280 正常排版
#    → 打开碧蓝航线系统自动横屏，逻辑分辨率正好变成 1280x720
#    → 截图直接就是 ALAS 要的尺寸，内容铺满无黑边，不需要裁剪缩放
# =============================================================================
set -u

WAIT_LOAD="${1:-20}"
ADB_BIN="${ADB_BIN:-/usr/bin/adb}"
SERIAL="${ADB_SERIAL:-127.0.0.1:5555}"
GAME_ACT="${GAME_ACT:-com.bilibili.azurlane/com.manjuu.azurlane.MainActivity}"
ALAS_DIR="${ALAS_DIR:-/root/AzurLaneAutoScript}"
WANT_SIZE="${WANT_SIZE:-720x1280}"
WANT_DENSITY="${WANT_DENSITY:-293}"

# 清掉 Termux 的环境污染，让容器内 adb / python 拿到干净的 Linux 环境
for v in ANDROID_DATA ANDROID_ROOT ANDROID_STORAGE ANDROID_ART_ROOT ANDROID_I18N_ROOT \
         ANDROID_TZDATA_ROOT EXTERNAL_STORAGE ASEC_MOUNTPOINT BOOTCLASSPATH \
         LD_PRELOAD LD_LIBRARY_PATH PYTHONHOME PYTHONPATH DEX2OATBOOTCLASSPATH; do
    unset "$v" 2>/dev/null || true
done
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export LANG=C.UTF-8
[ -f /root/.alas-env.sh ] && . /root/.alas-env.sh

A() { "$ADB_BIN" -s "$SERIAL" "$@"; }

adb_up() {
    "$ADB_BIN" start-server >/dev/null 2>&1 || true
    local i state
    for i in $(seq 1 10); do
        "$ADB_BIN" connect "$SERIAL" >/dev/null 2>&1 || true
        state=$("$ADB_BIN" devices 2>/dev/null | awk -v s="$SERIAL" '$1 == s {print $2}' | head -1)
        [ "$state" = "device" ] && return 0
        sleep 1
    done
    echo "!!! adb 连不上 $SERIAL" >&2
    "$ADB_BIN" devices >&2
    return 1
}

cur_size() {
    A shell dumpsys window 2>/dev/null | tr -d '\r' \
        | grep -o 'cur=[0-9]*x[0-9]*' | head -1 | sed 's/cur=//'
}

is_landscape() {
    local s="$1" w h
    [ -z "$s" ] && return 1
    w="${s%x*}"; h="${s#*x}"
    [ -n "$w" ] && [ -n "$h" ] && [ "$w" -gt "$h" ]
}

echo "[1/5] 连接 adb"
adb_up || exit 1
echo "    设备：$("$ADB_BIN" devices | awk -v s="$SERIAL" '$1 == s {print $1, $2}')"

echo "[2/5] 确保分辨率 = ${WANT_SIZE} @ ${WANT_DENSITY}dpi（竖屏基准）"
now_size=$(A shell wm size 2>/dev/null | tr -d '\r' | grep -o 'Override size: .*' | sed 's/Override size: //')
now_dens=$(A shell wm density 2>/dev/null | tr -d '\r' | grep -o 'Override density: .*' | sed 's/Override density: //')
if [ "$now_size" = "$WANT_SIZE" ] && [ "$now_dens" = "$WANT_DENSITY" ]; then
    echo "    已经是 ${WANT_SIZE} @ ${WANT_DENSITY}dpi，跳过"
else
    echo "    当前 override: size=${now_size:-无} density=${now_dens:-无}，开始设置"
    A shell wm size "$WANT_SIZE" >/dev/null 2>&1 || true
    A shell wm density "$WANT_DENSITY" >/dev/null 2>&1 || true
    sleep 2
    echo "    设置后: $(A shell wm size 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
fi
# 关掉渲染区裁剪层：现在是原生 720p，再裁一次会裁错
python3.10 - <<'PY' 2>/dev/null || true
import json
p = '/root/AzurLaneAutoScript/config/screen_adapt.json'
d = json.load(open(p, encoding='utf-8'))
if d.get('Enable'):
    d['Enable'] = False
    json.dump(d, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('    screen_adapt: 已关闭（原生 720p 不需要裁剪）')
PY

echo "[3/5] 唤醒屏幕"
# 2026-12-25：原来不管屏幕什么状态都 keyevent + sleep 1 + swipe + sleep 1（2.6s）。
# 先看一眼：已经亮屏且没锁屏（MIUI 正常挂机时的状态）就直接跳过，省 ~2.2s。
# 熄屏 / 有锁屏时才走原来的唤醒+上滑（注意：设了数字密码的话上滑解不开，只能靠指纹/密码）。
_awake=$(A shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -o 'mWakefulness=[A-Za-z]*' | cut -d= -f2)
_kg=$(A shell dumpsys window policy 2>/dev/null | tr -d '\r' | sed -n '/KeyguardServiceDelegate/,+2p' | grep -m1 -o 'showing=[a-z]*' | cut -d= -f2)
if [ "$_awake" = "Awake" ] && [ "$_kg" = "false" ]; then
    echo "    已亮屏且未锁屏，跳过"
else
    echo "    当前 wakefulness=${_awake:-?} keyguard=${_kg:-?}，执行唤醒+上滑"
    A shell input keyevent KEYCODE_WAKEUP >/dev/null 2>&1 || true
    sleep 1
    A shell input swipe 540 2000 540 600 300 >/dev/null 2>&1 || true
    sleep 1
fi

echo "[4/5] 启动碧蓝航线并等横屏（最多 40 秒）"
A shell am start -n "$GAME_ACT" 2>&1 | tr -d '\r' | sed 's/^/    /'
landed=no
for i in $(seq 1 20); do
    sz=$(cur_size)
    if is_landscape "$sz"; then
        echo "    已横屏：cur=$sz（第 ${i} 次探测）"
        landed=yes
        break
    fi
    sleep 2
done
[ "$landed" = "no" ] && echo "    警告：40 秒内还是竖屏，cur=$(cur_size)"
# 2026-12-25：原来是固定 `sleep $WAIT_LOAD`（25s）等游戏加载。
# 实测：热启动（游戏还在后台/停在登录页）<1s 就能接手；冷启动实测 18~35s 才出
# LOGIN_CHECK 登录页 —— 固定 25s 热启动白等 25 秒，冷启动又可能不够。
# 改成 c_wait_game_ready.py：用 ALAS 自己的模板轮询，识别到可接手画面立刻继续，
# 超时（WAIT_LOAD，现为 45s）也照常往下走；顺带把截图尺寸校验（原 [5/5]）一起做了。
echo "    等画面就绪 + 校验截图尺寸（最多 ${WAIT_LOAD} 秒，识别到立刻继续）"
cd "$ALAS_DIR" || exit 1
python3.10 deploy/Termux/c_wait_game_ready.py "$WAIT_LOAD"
rc=$?

echo ""
echo "--- 复核 ---"
echo "  wm     : $(A shell wm size 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
echo "  density: $(A shell wm density 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
echo "  cur    : $(cur_size)"
echo "  适配层 : $(tr -d '\n' < "$ALAS_DIR/config/screen_adapt.json" 2>/dev/null)"
echo "---"
exit $rc
