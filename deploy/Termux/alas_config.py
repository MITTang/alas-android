"""
ALAS 配置读写工具（在容器内运行，供 APP 调用）

为什么单独做这个：
    APP 是手写 Java、没有 gradle，不适合在手机里做复杂的 JSON 编辑。
    alas.json 是嵌套结构（Reward → Scheduler → Enable），手写 JSON 字符串极易出错。
    所以把读写都放在容器侧用 python 的 json 模块做，APP 只负责发指令和显示结果。

用法：
    python3.10 alas_config.py scheduler              # 所有任务的调度状态，输出 JSON
    python3.10 alas_config.py dump <Block>           # 某个任务块的全部参数，输出 JSON
    python3.10 alas_config.py get <Dotted.Path>      # 读单个值
    python3.10 alas_config.py set <Dotted.Path> <v>  # 写单个值，自动转 bool/int/float/str
    python3.10 alas_config.py enable <Block> <0|1>   # 开关某个挂机任务
    python3.10 alas_config.py reset                  # 所有任务的「下次运行」改为现在（换号用）
"""
import datetime
import json
import os
import re
import shutil
import sys

BASE = "/root/AzurLaneAutoScript"
CFG = os.path.join(BASE, "config", "alas.json")
TPL = os.path.join(BASE, "config", "template.json")


def load():
    if not os.path.exists(CFG):
        # 首次运行前 alas.json 还不存在，用官方模板生成一份，保证结构完整
        if not os.path.exists(TPL):
            die("找不到 %s，也没有模板 %s" % (CFG, TPL))
        d = json.load(open(TPL, encoding="utf-8"))
        write(d)
        return d
    return json.load(open(CFG, encoding="utf-8"))


def write(d):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    if os.path.exists(CFG):
        try:
            shutil.copy2(CFG, CFG + ".bak")
        except Exception:
            pass
    # indent 保持和官方一致，避免整个文件被压平导致 diff 巨大
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def die(msg):
    print("ERROR: " + msg)
    sys.exit(2)


def scheduler(d):
    """列出所有带 Scheduler 的任务块。这就是 WebUI 里『调度器 / 等待中 / 队列中』的数据源"""
    out = []
    for name, blk in d.items():
        if not isinstance(blk, dict):
            continue
        s = blk.get("Scheduler")
        if not isinstance(s, dict) or "Command" not in s:
            continue
        cmd = s.get("Command")
        if not cmd:
            continue
        out.append({
            "block": name,
            "command": cmd,
            "enable": bool(s.get("Enable")),
            "next_run": str(s.get("NextRun", "")),
            "success": str(s.get("SuccessInterval", "")),
            "failure": str(s.get("FailureInterval", "")),
            "server_update": str(s.get("ServerUpdate", "")),
        })
    out.sort(key=lambda x: x["block"])
    return out


# 手机端最常改的参数。APP 不做完整的 1300 项表单，只把这些做成可编辑列表，
# 其余参数走 `dump <Block>` 按任务块浏览。
#
# 主线那一组要放全：用户最常干的事就是「换一关打」，如果只丢一个开关进去，
# 看起来就像根本没有这个功能。下面把 Campaign / StopCondition / Fleet /
# Submarine 里真正会被改的项都列出来，名字用中文，用户不用去啃 Fleet.FleetOrder。
COMMON = [
    ("设备", "截图方式", "Alas.Emulator.ScreenshotMethod", None),
    ("设备", "控制方式", "Alas.Emulator.ControlMethod", None),
    ("设备", "设备串号", "Alas.Emulator.Serial", None),
    ("设备", "游戏包名", "Alas.Emulator.PackageName", None),
    ("设备", "服务器", "Alas.Emulator.ServerName", ["cn", "en", "jp", "kr", "tw"]),
    ("设备", "截图间隔", "Alas.Optimization.ScreenshotInterval", None),

    # ---- 主线打捞 ----
    ("主线", "打哪一关", "Main.Campaign.Name", "CHAPTER"),
    ("主线", "关卡难度", "Main.Campaign.Mode", ["normal", "hard"]),
    ("主线", "周回次数", "Main.StopCondition.RunCount", None),
    ("主线", "石油下限", "Main.StopCondition.OilLimit", None),
    ("主线", "停刷条件", "Main.StopCondition.MapAchievement",
     ["non_stop", "100_percent_clear", "map_3_stars", "threat_safe",
      "threat_safe_without_3_stars"]),
    ("主线", "自动升图", "Main.StopCondition.StageIncrease", None),
    ("主线", "出新船就换图", "Main.StopCondition.GetNewShip", None),
    ("主线", "道中舰队", "Main.Fleet.Fleet1", None),
    ("主线", "BOSS 舰队", "Main.Fleet.Fleet2", None),
    ("主线", "出击顺序", "Main.Fleet.FleetOrder",
     ["fleet1_mob_fleet2_boss", "fleet1_boss_fleet2_mob", "fleet1_all", "fleet2_all"]),
    ("主线", "自动寻敌", "Main.Campaign.UseAutoSearch", None),
    ("主线", "连续作战", "Main.Campaign.UseClearMode", None),
    ("主线", "防伏击", "Main.Campaign.AmbushEvade", None),
    ("主线", "潜艇模式", "Main.Submarine.Mode",
     ["do_not_use", "hunt_mode", "boss_mode", "standby_mode"]),
    ("主线", "潜艇舰队", "Main.Submarine.Fleet", None),
    ("主线", "心情控制", "Main.Emotion.Fleet1Control",
     ["keep_exp_days", "calculate", "prevent_green_face", "prevent_red_face"]),
    ("主线", "主线挂机", "Main.Scheduler.Enable", None),

    # ---- 活动图（对应 PC 端 WebUI 里的 Event 任务）----
    # PC 端活动图不是「填 16-4」，而是两件事：选活动 + 选这个活动里的第几张图。
    # 活动关卡随版本变化（A1~D3 是老式，T1~T6 / HT 是新式），所以「打哪一关」
    # 的候选必须跟着上面选的「当前活动」动态扫，不能写死。
    ("活动图", "当前活动", "Event.Campaign.Event", "EVENTS"),
    ("活动图", "打哪一关", "Event.Campaign.Name", "EVENT_STAGE"),
    ("活动图", "关卡难度", "Event.Campaign.Mode", ["normal", "hard"]),
    ("活动图", "周回次数", "Event.StopCondition.RunCount", None),
    ("活动图", "石油下限", "Event.StopCondition.OilLimit", None),
    ("活动图", "停刷条件", "Event.StopCondition.MapAchievement",
     ["non_stop", "100_percent_clear", "map_3_stars", "threat_safe",
      "threat_safe_without_3_stars"]),
    ("活动图", "自动寻敌", "Event.Campaign.UseAutoSearch", None),
    ("活动图", "连续作战", "Event.Campaign.UseClearMode", None),
    ("活动图", "活动挂机", "Event.Scheduler.Enable", None),

    ("日常收菜", "收石油", "Reward.Reward.CollectOil", None),
    ("日常收菜", "收金币", "Reward.Reward.CollectCoin", None),
    ("日常收菜", "收经验", "Reward.Reward.CollectExp", None),
    ("日常收菜", "收任务奖励", "Reward.Reward.CollectMission", None),
    ("日常收菜", "挂机开关", "Reward.Scheduler.Enable", None),
    ("委托", "过滤器预设", "Commission.Commission.PresetFilter", None),
    ("委托", "筛选大委托", "Commission.Commission.DoMajorCommission", None),
    ("科研", "魔方使用", "Research.Research.UseCube", None),
    ("科研", "金币使用", "Research.Research.UseCoin", None),
    ("科研", "过滤器预设", "Research.Research.PresetFilter", None),
    ("宿舍", "收取", "Dorm.Dorm.Collect", None),
    ("宿舍", "投喂", "Dorm.Dorm.Feed", None),
    ("战术教室", "挂机开关", "Tactical.Scheduler.Enable", None),
    ("战术教室", "自动加学员", "Tactical.AddNewStudent.Enable", None),
    ("演习", "挂机开关", "Exercise.Scheduler.Enable", None),
    ("演习", "对手选择", "Exercise.Exercise.OpponentChooseMode", None),
    ("指挥喵", "挂机开关", "Meowfficer.Scheduler.Enable", None),
    ("大舰队", "挂机开关", "Guild.Scheduler.Enable", None),
]

# 「打哪一关」的候选。ALAS 官方的候选是跟着账号已通关进度动态变的，
# 在手机上算不动，所以直接列成静态表 —— 覆盖常规 10~15 章，
# 用户在 APP 里点一下就换图，不用手打 "12-4" 这种还得记格式。
def _scan_main_chapters():
    """
    直接扫 ALAS 自己的关卡文件生成关卡列表，而不是硬编码。

    campaign/campaign_main/ 下每张图一个 campaign_<章>_<关>.py，ALAS 支持到哪
    就列到哪。原来这里写死 10-1~15-4，结果 16-1~16-4 和 1-1~9-4 都选不到，
    用户报「看不到 16 关以后的内容」就是这个原因。以后游戏加新章节，只要
    ALAS 更新带上了新文件，这里自动跟上，不用再改代码。
    """
    out = []
    d = os.path.join(BASE, "campaign", "campaign_main")
    try:
        names = os.listdir(d)
    except OSError:
        names = []
    pairs = set()
    for n in names:
        m = re.match(r"campaign_(\d+)_(\d+)\.py$", n)
        if m:
            pairs.add((int(m.group(1)), int(m.group(2))))
    for ch, st in sorted(pairs):
        out.append("%d-%d" % (ch, st))
    return out


CHAPTERS = _scan_main_chapters()
if not CHAPTERS:
    # 扫不到（例如 ALAS 目录结构变了）就退回一份覆盖全主线的兜底列表
    for _ch in range(1, 17):
        for _st in (1, 2, 3, 4):
            CHAPTERS.append("%d-%d" % (_ch, _st))


def _scan_events():
    """
    活动图的合法值就是 campaign/ 下除 campaign_main 以外的目录名
    （event_20231221_cn 这种），同样走扫描，避免写死过期活动。
    倒序排列：最新的活动排最前，玩家基本只用最新的那个。
    """
    out = []
    try:
        root = os.path.join(BASE, "campaign")
        for n in sorted(os.listdir(root), reverse=True):
            if n.startswith("event_") and os.path.isdir(os.path.join(root, n)):
                out.append(n)
    except OSError:
        pass
    return out


# 事件图（活动）入口
EVENT_CHAPTERS = _scan_events()


# ---------------------------------------------------------------------------
# 活动的中文名
#
# PC 端 WebUI 的「活动名」下拉里显示的不是目录名 event_20261022_cn，而是
# module/config/i18n/zh-CN.json 里 Campaign.Event 的中文名（飓风与雾霭回廊）。
# 手机端原来直接把目录名丢给用户，玩家认不出那是哪张活动图 ——
# 「活动图没有像 PC 端那样显示活动名称」的根因就在这里。
# 这里读 PC 端同一份 i18n，读不到再退回 campaign/Readme.md 的表格，最后退回目录名。
# ---------------------------------------------------------------------------

def _load_event_names():
    names = {}
    try:
        p = os.path.join(BASE, "module", "config", "i18n", "zh-CN.json")
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        table = (data.get("Campaign") or {}).get("Event") or {}
        for k, v in table.items():
            if k in ("name", "help", "_info"):
                continue
            if isinstance(v, str) and v.strip():
                names[k] = v.strip()
    except Exception:
        names = {}
    if names:
        return names
    # 兜底：campaign/Readme.md 的表 | 上线日期 | 目录 | 英文名 | 中文名 | ...
    try:
        p = os.path.join(BASE, "campaign", "Readme.md")
        with open(p, encoding="utf-8") as f:
            for line in f:
                if not line.startswith("|"):
                    continue
                cols = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cols) < 4:
                    continue
                folder = cols[1].replace(" ", "_")
                if not folder.startswith(("event_", "raid_", "war_archives_")):
                    continue
                if folder not in names and cols[3] and cols[3] != "-":
                    names[folder] = cols[3]
    except Exception:
        pass
    return names


EVENT_NAMES = _load_event_names()


def event_name(folder):
    """目录名 → 中文活动名；查不到就原样返回目录名，绝不给空串"""
    if not folder:
        return ""
    if folder == "campaign_main":
        return EVENT_NAMES.get("campaign_main", "主线图")
    return EVENT_NAMES.get(folder, folder)


def _event_label(folder):
    """
    下拉列表里显示的那一行字。

    复刻活动会让两个目录共用一个中文名，只给名字用户分不出是哪一个，
    这类就在后面补上目录里的日期：飓风与雾霭回廊 · 20261022。
    """
    if not folder:
        return ""
    if folder == "campaign_main":
        return EVENT_NAMES.get("campaign_main", "主线图")
    name = EVENT_NAMES.get(folder, folder)
    same = [f for f in EVENT_CHAPTERS if EVENT_NAMES.get(f, f) == name]
    if len(same) > 1:
        m = re.search(r"(\d{8})", folder)
        if m:
            return "%s · %s" % (name, m.group(1))
    return name


_EVENT_FROM_LABEL = None


def event_from_label(raw):
    """把界面上选的那行字（中文名 / 带日期 / 目录名）还原成配置里的目录名"""
    global _EVENT_FROM_LABEL
    s = str(raw or "").strip()
    if not s:
        return s
    if _EVENT_FROM_LABEL is None:
        m = {}
        for f in EVENT_CHAPTERS:
            m[f] = f
            m[_event_label(f)] = f
            # 同名活动只留第一个，避免「飓风与雾霭回廊」这种名字指向不明；
            # 真要区分，下拉里给的是带日期的那一行
            m.setdefault(EVENT_NAMES.get(f, f), f)
        m[EVENT_NAMES.get("campaign_main", "主线图")] = "campaign_main"
        m["campaign_main"] = "campaign_main"
        _EVENT_FROM_LABEL = m
    return _EVENT_FROM_LABEL.get(s, s)


def event_label_list(with_main=False):
    """活动名下拉的候选（给界面看的中文行），最新的排最前"""
    out = [_event_label(f) for f in EVENT_CHAPTERS]
    if with_main:
        out.append(EVENT_NAMES.get("campaign_main", "主线图"))
    return out


def _is_event_field(path):
    """只有活动块（Event / Event2 / 刷红尖尖）的 Campaign.Event 才换中文名"""
    return path.endswith(".Campaign.Event") and path.split(".")[0] in (
        "Event", "Event2", "GemsFarming")


# 活动图关卡名的排序，按玩家习惯：A → B → C → D → T → HT → TS → SP
_STAGE_PREFIX_ORDER = {"a": 1, "b": 2, "c": 3, "d": 4, "t": 5, "ht": 6, "ts": 7, "sp": 8}


def _stage_sort_key(name):
    m = re.match(r"(ht|ts|sp|a|b|c|d|t)(\d*)", name)
    if not m:
        return (99, 0, name)
    prefix, num = m.group(1), m.group(2)
    return (_STAGE_PREFIX_ORDER.get(prefix, 99), int(num) if num else 0)


_CAPSULE_CACHE = {}


def capsule_rerun_events(event):
    """
    轻量复刻（Capsule Rerun，官方叫「自选轻量复刻」，如 event_20261203_cn）自己没有地图文件，
    真正的关卡来自 campaign_base.py 里 CAPSULE_RERUN_EVENTS 列出的那一串历史活动。
    上游 20261204 才加的这套逻辑（module/event/capsule_rerun.py），
    所以这里也要跟着认：目录里没关卡不等于活动选错了。
    """
    if event in _CAPSULE_CACHE:
        return _CAPSULE_CACHE[event]
    result = []
    path = os.path.join(BASE, "campaign", event, "campaign_base.py")
    try:
        src = open(path, encoding="utf-8").read()
    except OSError:
        _CAPSULE_CACHE[event] = result
        return result
    if "CAPSULE_RERUN_EVENTS" in src:
        result = re.findall(r"['\"](event_\d{8}_cn)['\"]", src)
    _CAPSULE_CACHE[event] = result
    return result


def is_capsule_rerun(event):
    """这个活动目录是不是「自选轻量复刻」容器"""
    return bool(capsule_rerun_events(event))


def _scan_event_stages(event):
    """
    某个活动里 ALAS 真正带了地图文件的关卡 = 该活动目录下的 .py 文件名。

    这是「照 PC 端移植」的关键：不同活动的关卡结构完全不一样 ——
    老活动是 A1~A3 / B1~B3 / C1~C3 / D1~D3 + SP，
    2024-12 之后的新活动改成 T1~T6 + HT1~HT4（困难）+ SP。
    如果手机端不管活动是什么都按主线那样填 16-4，或者按老经验填 D3，
    ALAS 就会 `Map file not found` 直接 RequestHumanTakeover —— 表现就是
    「活动图跑不了」，其实是关卡名和这个活动的目录对不上。

    返回大写名（A1 / D3 / SP / T1），ALAS 内部用 to_map_file_name 自动转小写。
    """
    if not event or event == "campaign_main":
        return CHAPTERS
    folder = os.path.join(BASE, "campaign", event)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    stages = []
    for n in names:
        if not n.endswith(".py"):
            continue
        base = n[:-3]
        if base in ("campaign_base", "__init__", "assets"):
            continue
        if not re.match(r"(sp|a|b|c|d|t|ht|ts)\d*$", base):
            continue
        stages.append(base)
    if not stages:
        # 自选轻量复刻容器没有自己的地图，把候选复刻活动的关卡取并集：
        # 老活动 A1~A3/B1~B3/C1~C3/D1~D3 + SP，新一点的是 T1~T6 + HT1~HT4 + SP。
        seen = set()
        for folder in capsule_rerun_events(event):
            for s in _scan_event_stages(folder):
                if s not in seen:
                    seen.add(s)
                    stages.append(s.lower())
    stages.sort(key=_stage_sort_key)
    return [s.upper() for s in stages]


def options_for(d, path, options):
    """
    把 COMMON 里声明的候选展开成真正的列表。

    特殊值：
      "CHAPTER"    主线关卡，扫 campaign_main 生成
      "EVENTS"     活动名，扫 campaign/event_* 生成
      "EVENT_STAGE"活动关卡，跟着「当前选的活动」动态生成 ——
                   这个必须是动态的，写死一份就没法覆盖 T 图和 ABCD 图两种活动。
    其余 None 表示自由输入，返回 None 让 APP 弹输入框。
    """
    if options is None:
        return None
    if options == "CHAPTER":
        return CHAPTERS
    if options == "EVENTS":
        # 活动在前（最常用），主线图放最后 —— 它表示「这个任务去跑主线」。
        # 给的是中文名，跟 PC 端 WebUI 的下拉一致；写回去时由 event_from_label 还原目录名。
        return event_label_list(with_main=True)
    if options == "EVENT_STAGE":
        # 取不到当前活动（比如 Event 块结构变了）就退回主线列表，不给空数组，
        # 空数组会让 APP 弹一个没有任何选项的选择框，看着像坏了
        return _scan_event_stages(safe_get(d, "Event.Campaign.Event")) or CHAPTERS
    if isinstance(options, list):
        return options
    return None



def safe_get(d, path):
    """取不到就返回 None，不打印错误 —— common() 的输出必须是干净的 JSON"""
    cur = d
    for seg in path.split("."):
        if not isinstance(cur, dict) or seg not in cur:
            return None
        cur = cur[seg]
    return cur


def common(d):
    """一次性返回所有常用参数，避免手机端为每个参数各起一次 proot"""
    out = []
    for group, name, path, opts in COMMON:
        val = safe_get(d, path)
        if val is None:
            continue
        item = {"group": group, "name": name, "path": path,
                "value": val, "type": type(val).__name__}
        # 活动名一律显示中文（跟 PC 端 WebUI 一样），目录名留在 raw 里备查
        if _is_event_field(path) and isinstance(val, str):
            item["raw"] = val
            item["value"] = _event_label(val)
        o = options_for(d, path, opts)
        if o:
            item["options"] = o
        out.append(item)
    return out


# =============================================================================
# 字段汉化表
#
# 按「块内相对路径」写 key，这样 common（完整路径）和 dump（块内路径）
# 都能复用同一份表。没收录的字段会退回英文原名，不会崩。
# 主力覆盖 Main / 通用 Scheduler，这是用户真正会去改的两处；
# 其余任务块按需补，别为了凑数写一堆没人改的翻译。
# =============================================================================
LEAF_ZH = {
    # ---- 调度器通用 ----
    "Scheduler.Enable": "挂机开关",
    "Scheduler.NextRun": "下次运行",
    "Scheduler.Command": "任务名",
    "Scheduler.SuccessInterval": "成功间隔（秒）",
    "Scheduler.FailureInterval": "失败间隔（秒）",
    "Scheduler.ServerUpdate": "每日刷新时间",

    # ---- 主线 Campaign ----
    "Campaign.Name": "打哪一关",
    "Campaign.Event": "活动名",
    "Campaign.Mode": "关卡难度",
    "Campaign.UseClearMode": "连续作战",
    "Campaign.UseFleetLock": "舰队锁定",
    "Campaign.UseAutoSearch": "自动寻敌",
    "Campaign.Use2xBook": "双倍经验书",
    "Campaign.AmbushEvade": "规避伏击",

    # ---- 停止条件 ----
    "StopCondition.OilLimit": "石油下限",
    "StopCondition.RunCount": "周回次数",
    "StopCondition.MapAchievement": "停刷条件",
    "StopCondition.StageIncrease": "自动升图",
    "StopCondition.GetNewShip": "出新船就换图",
    "StopCondition.ReachLevel": "练到多少级",

    # ---- 舰队 ----
    "Fleet.Fleet1": "道中舰队",
    "Fleet.Fleet2": "BOSS 舰队",
    "Fleet.Fleet1Formation": "一队阵型",
    "Fleet.Fleet2Formation": "二队阵型",
    "Fleet.Fleet1Mode": "一队模式",
    "Fleet.Fleet2Mode": "二队模式",
    "Fleet.Fleet1Step": "一队步数",
    "Fleet.Fleet2Step": "二队步数",
    "Fleet.FleetOrder": "出击顺序",

    # ---- 潜艇 ----
    "Submarine.Fleet": "潜艇舰队",
    "Submarine.Mode": "潜艇模式",
    "Submarine.AutoSearchMode": "潜艇待机方式",
    "Submarine.DistanceToBoss": "距 BOSS 距离",

    # ---- 心情 ----
    "Emotion.Mode": "心情计算方式",
    "Emotion.Fleet1Value": "一队心情值",
    "Emotion.Fleet2Value": "二队心情值",
    "Emotion.Fleet1Record": "一队记录时间",
    "Emotion.Fleet2Record": "二队记录时间",
    "Emotion.Fleet1Control": "一队心情控制",
    "Emotion.Fleet2Control": "二队心情控制",
    "Emotion.Fleet1Recover": "一队恢复方式",
    "Emotion.Fleet2Recover": "二队恢复方式",
    "Emotion.Fleet1Oath": "一队全员婚舰",
    "Emotion.Fleet2Oath": "二队全员婚舰",

    # ---- 血量控制 ----
    "HpControl.UseHpBalance": "血量均衡",
    "HpControl.UseEmergencyRepair": "紧急维修",
    "HpControl.UseLowHpRetreat": "低血量撤退",
    "HpControl.HpBalanceThreshold": "均衡阈值",
    "HpControl.HpBalanceWeight": "均衡权重",
    "HpControl.RepairUseSingleThreshold": "单体维修阈值",
    "HpControl.RepairUseMultiThreshold": "群体维修阈值",
    "HpControl.LowHpRetreatThreshold": "撤退阈值",

    # ---- 敌人筛选 ----
    "EnemyPriority.EnemyScaleBalanceWeight": "敌人强度权重",

    # ---- 日常收菜 ----
    "Reward.CollectOil": "收石油",
    "Reward.CollectCoin": "收金币",
    "Reward.CollectExp": "收经验",
    "Reward.CollectMission": "收任务奖励",

    # ---- 委托 ----
    "Commission.PresetFilter": "委托过滤器预设",
    "Commission.DoMajorCommission": "筛选大委托",

    # ---- 科研 ----
    "Research.UseCube": "魔方使用",
    "Research.UseCoin": "金币使用",
    "Research.UsePart": "图纸使用",
    "Research.PresetFilter": "科研过滤器预设",

    # ---- 宿舍 ----
    "Dorm.Collect": "收取",
    "Dorm.Feed": "投喂",

    # ---- 演习 ----
    "Exercise.OpponentChooseMode": "对手选择",

    # ---- 设备 ----
    "Emulator.ScreenshotMethod": "截图方式",
    "Emulator.ControlMethod": "控制方式",
    "Emulator.Serial": "设备串号",
    "Emulator.PackageName": "游戏包名",
    "Emulator.ServerName": "服务器",
    "Emulator.ScreenshotInterval": "截图间隔",
    "Optimization.ScreenshotInterval": "截图间隔",
    "Optimization.WhenTaskQueueEmpty": "队列空时",
    "Optimization.WhenScheduleTaskQueueEmpty": "调度队列空时",
}

# 块名中文（APP 侧也有一份，但数据层统一后 dump 的标题直接可用）
BLOCK_ZH = {
    "Alas": "全局",
    "General": "通用",
    "Main": "主线 1",
    "Main2": "主线 2",
    "Main3": "主线 3",
    "Reward": "日常收菜",
    "Commission": "委托",
    "Research": "科研",
    "Dorm": "宿舍",
    "Tactical": "战术教室",
    "Exercise": "演习",
    "Meowfficer": "指挥喵",
    "Guild": "大舰队",
    "Hard": "困难图",
    "Daily": "每日任务",
    "Event": "活动",
    "EventShop": "活动商店",
    "OpsiDaily": "大世界日常",
    "OpsiExplore": "大世界探索",
    "OpsiShop": "大世界商店",
    "OpsiVoucher": "大世界兑换",
    "OpsiObscure": "大世界隐秘海域",
    "OpsiAbyssal": "大世界深渊海域",
    "Restart": "重启游戏",
    "Freebies": "免费福利",
    "Gacha": "建造",
    "Shipyard": "研发船坞",
    "Awaken": "觉醒",
    "Raid": "共斗",
    "Coalition": "联合行动",
    "WarArchives": "作战档案",
    "PrivateQuarters": "宿舍区",
    "ShopFrequent": "常驻商店",
    "ShopOnce": "限购商店",
    "IslandBusiness": "岛屿商业",
    "IslandCollect": "岛屿收获",
    "IslandOrder": "岛屿订单",
    "IslandProduction": "岛屿生产",
}


def leaf_zh(path):
    """块内相对路径 → 中文名；没有就返回 None 让调用方退回原名"""
    return LEAF_ZH.get(path)


# dump（按任务块浏览）时的枚举候选，key 同样是块内相对路径。
# 和 COMMON 的那一份分开写，因为这里要覆盖到每个块自己的枚举字段。
DUMP_OPTIONS = {
    "Campaign.Mode": ["normal", "hard"],
    "StopCondition.MapAchievement":
        # 取自 argument.yaml 的真实枚举，别再用 stop_when_finished /
        # stop_when_all_cleared 那两个旧值：它们是 ALAS 老版本的写法，
        # 新版配置只认下面这 5 个，传旧值 ALAS 会当无效值忽略掉。
        ["non_stop", "100_percent_clear", "map_3_stars", "threat_safe",
         "threat_safe_without_3_stars"],
    "Fleet.FleetOrder":
        ["fleet1_mob_fleet2_boss", "fleet1_boss_fleet2_mob", "fleet1_all", "fleet2_all"],
    "Fleet.Fleet1Formation":
        ["line_ahead", "double_line", "diamond"],
    "Fleet.Fleet2Formation":
        ["line_ahead", "double_line", "diamond"],
    "Fleet.Fleet1Mode": ["combat_auto", "combat_manual", "standby"],
    "Fleet.Fleet2Mode": ["combat_auto", "combat_manual", "standby"],
    "Submarine.Mode": ["do_not_use", "hunt_mode", "boss_mode", "standby_mode"],
    "Submarine.AutoSearchMode": ["sub_standby", "sub_auto_call"],
    "Submarine.DistanceToBoss":
        ["to_boss_position", "1_grid_to_boss", "2_grid_to_boss", "use_auto_search_keep"],
    "Emotion.Mode": ["calculate", "keep_exp_days", "do_not_calculate"],
    "Emotion.Fleet1Control":
        ["keep_exp_days", "calculate", "prevent_green_face", "prevent_red_face",
         "prevent_yellow_face"],
    "Emotion.Fleet2Control":
        ["keep_exp_days", "calculate", "prevent_green_face", "prevent_red_face",
         "prevent_yellow_face"],
    "Emotion.Fleet1Recover": ["not_in_dormitory", "no_recover"],
    "Emotion.Fleet2Recover": ["not_in_dormitory", "no_recover"],
    "EnemyPriority.EnemyScaleBalanceWeight":
        ["default_mode", "S3_empy", "S3_light", "S3_priority", "S3_only"],
    "Emulator.ScreenshotMethod": ["ADB", "uiautomator2", "aas", "DroidCast",
                                  "DroidCast_raw", "nemu_ipc"],
    "Emulator.ControlMethod": ["MaaTouch", "ADB", "uiautomator2", "minitouch"],
    "Emulator.ServerName": ["cn", "en", "jp", "kr", "tw"],
}


MAIN_STAGE_RE = re.compile(r"\d{1,2}[-_]\d")


def dump_options(block, path, d=None):
    """
    按任务块给候选：主线块列主线章节，活动块列「当前活动」里真实存在的关卡。

    原来这里是「一份候选给所有块」，结果在 Event 块里也能选到 16-4 ——
    而那活动根本没有 16-4，选中就等于让 ALAS 必然失败。
    """
    if path == "Campaign.Name":
        if block in ("Main", "Main2", "Main3"):
            return CHAPTERS
        if block in ("Event", "Event2", "GemsFarming"):
            event = safe_get(d, block + ".Campaign.Event") if d else None
            return _scan_event_stages(event) or CHAPTERS
        return None
    if path == "Campaign.Event":
        # 「按任务块浏览」里也是中文名，点一下选的还是同一个目录
        return event_label_list(with_main=True)
    return DUMP_OPTIONS.get(path)


def flatten(o, pre=""):
    """打平成 点路径 → 值，APP 端直接展示成可编辑列表"""
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            p = (pre + "." + k) if pre else k
            if isinstance(v, dict):
                if v:
                    out += flatten(v, p)
                else:
                    out.append((p, {}))
            elif isinstance(v, list):
                out.append((p, v))
            else:
                out.append((p, v))
    return out


def get_path(d, path):
    cur = d
    for seg in path.split("."):
        if not isinstance(cur, dict) or seg not in cur:
            die("路径不存在: " + path)
        cur = cur[seg]
    return cur


def normalize_time(raw):
    """把用户输入的时间补成 ALAS 认的 "%Y-%m-%d %H:%M:%S"。

    为什么必须补零：ALAS 用 datetime.fromisoformat 解析配置里的时间，
    它只认两位的小时。界面手输「9:30」写成「2026-11-22 9:30:00」，
    fromisoformat 直接 ValueError，next_run 保持字符串，
    alas.py 的 `task.next_run > datetime.now()` 就 TypeError，调度器一启动就崩。

    接受：20:30 / 20:30:00 / 11-22 20:30 / 2026-11-22 20:30[:00]
    空字符串 = 立刻运行（写成当前时间）。
    其它一律报错，不给写进配置的机会。
    """
    s = (raw or "").strip()
    s = s.replace("/", "-").replace("：", ":").replace("　", " ")
    s = re.sub(r"\s+", " ", s)
    if not s:
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    parts = s.split(" ")
    date_part = parts[0] if len(parts) >= 2 else None
    time_part = parts[1] if len(parts) >= 2 else parts[0]

    t = time_part.split(":")
    if len(t) < 2 or len(t) > 3:
        die("时间格式不对（要 20:30 或 2026-11-22 20:30:00）：" + raw)
    try:
        hh, mm = int(t[0]), int(t[1])
        ss = int(t[2]) if len(t) == 3 else 0
    except ValueError:
        die("时间的时分秒必须是数字：" + raw)
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        die("时间超出范围（时 0-23、分秒 0-59）：" + raw)

    now = datetime.datetime.now()
    y, mo, da = now.year, now.month, now.day
    if date_part:
        d = date_part.split("-")
        try:
            if len(d) == 3:
                y, mo, da = int(d[0]), int(d[1]), int(d[2])
            elif len(d) == 2:
                mo, da = int(d[0]), int(d[1])
            else:
                die("日期格式不对（要 2026-11-22 或 11-22）：" + raw)
        except ValueError:
            die("日期里的年月日必须是数字：" + raw)
        if not (1 <= mo <= 12 and 1 <= da <= 31):
            die("日期超出范围：" + raw)
    try:
        dt = datetime.datetime(y, mo, da, hh, mm, ss)
    except ValueError:
        die("这个日期不存在：" + raw)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def set_path(d, path, raw):
    segs = path.split(".")
    cur = d
    for seg in segs[:-1]:
        if not isinstance(cur, dict):
            die("路径不可写: " + path)
        if seg not in cur or not isinstance(cur[seg], dict):
            cur[seg] = {}
        cur = cur[seg]
    last = segs[-1]
    if not isinstance(cur, dict):
        die("路径不可写: " + path)

    old = cur.get(last)
    # 「下次运行」是时间字段：一律过 normalize_time（补零 + 校验），
    # 空值就写成当前时间 = 立刻运行。绝不把脏时间写进配置。
    if last == "NextRun":
        cur[last] = normalize_time(raw)
        return old, cur[last]
    # 类型跟着原值走，避免把 "120-240" 这种字符串区间写成数字
    if isinstance(old, bool):
        val = raw.strip().lower() in ("1", "true", "yes", "on")
    elif isinstance(old, int):
        try:
            val = int(raw)
        except ValueError:
            die("原值是整数，给的不是: " + raw)
    elif isinstance(old, float):
        try:
            val = float(raw)
        except ValueError:
            die("原值是小数，给的不是: " + raw)
    elif isinstance(old, list):
        val = [x.strip() for x in raw.split(",")]
    else:
        val = raw
    cur[last] = val
    return old, val


def check_stage(d, path, raw):
    """
    写「打哪一关」之前先核对：这个名字在目标任务/活动里到底有没有地图文件。

    为什么必须拦：ALAS 找不到地图文件时是 RequestHumanTakeover 直接中止，
    日志里只有一行 Map file not found —— 用户看到的就是「点了开始，什么都没发生」。
    在写入时就拦下来并列出这个活动真正支持的关卡，比让他跑一次失败再翻日志好得多。
    """
    if not path.endswith(".Campaign.Name"):
        return
    block = path.split(".")[0]
    name = str(raw).strip().upper().replace(" ", "")
    if MAIN_STAGE_RE.match(name):
        return  # 16-4 / 12_4 这种主线写法，交给 ALAS 自己处理
    event = safe_get(d, block + ".Campaign.Event") or "campaign_main"
    stages = _scan_event_stages(event)
    if not stages:
        die("找不到活动 %s 的关卡，活动名对吗？可用活动：%s"
            % (event, ", ".join(event_label_list()) or "（没有扫到任何活动目录）"))
    # B-1 / b.1 这种写法 ALAS 自己会归一成 b1，这里一起归一后再比对
    norm = re.sub(r"[-\s.]", "", name)
    if norm not in stages:
        if event == "campaign_main":
            die("%s 是主线任务，只认 16-4 这种章节号；活动图请改「活动图」分组里的"
                "打哪一关（那条会跟着活动动态列关卡）" % block)
        die("活动「%s」里没有 %s。它支持：%s"
            % (_event_label(event), raw, ", ".join(stages)))


def fix_stage_on_event_change(d, path, raw):
    """
    换活动时把「打哪一关」一起修好。

    A1~D3 和 T1~T6 是两套完全不同的关卡体系，只改活动名不改关卡名，
    留下的就是一个必定失败、但看起来完全正常的配置。与其等用户踩，
    不如换活动时顺手把不存在的关卡改成新活动的第一张图，并在结果里说明。
    """
    if not path.endswith(".Campaign.Event"):
        return None
    block = path.split(".")[0]
    if block not in ("Event", "Event2", "GemsFarming"):
        return None
    stages = _scan_event_stages(str(raw).strip())
    if not stages:
        die("找不到活动 %s 的关卡，活动名对吗？可用活动：%s"
            % (raw, ", ".join(event_label_list())))
    cur = safe_get(d, block + ".Campaign.Name")
    cur_s = str(cur).strip().upper().replace(" ", "")
    if cur_s in stages:
        return None
    new = stages[0]
    if block not in d or "Campaign" not in d[block]:
        return None
    d[block]["Campaign"]["Name"] = new
    return "%s 换到「%s」后没有 %s，已自动改成 %s" % (
        block, _event_label(str(raw).strip()), cur, new)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    op = sys.argv[1]

    # scheduler 只读，不需要备份写入
    d = load()

    if op == "scheduler":
        print(json.dumps(scheduler(d), ensure_ascii=False))
        return 0

    if op == "common":
        print(json.dumps(common(d), ensure_ascii=False, default=str))
        return 0

    if op == "dump":
        if len(sys.argv) < 3:
            die("缺 Block 名")
        blk = sys.argv[2]
        if blk not in d:
            die("没有这个任务块: " + blk)
        items = flatten(d[blk])
        # 每个叶子都带上中文名和候选值：APP 直接显示中文，
        # 点进去如果是枚举就给选择列表，不用背 "fleet1_mob_fleet2_boss" 这种值。
        out = []
        for k, v in items:
            row = {"path": k, "value": v}
            # 活动名在这里也换成中文，APP 显示「飓风与雾霭回廊」而不是目录名
            if k == "Campaign.Event" and blk in ("Event", "Event2", "GemsFarming") \
                    and isinstance(v, str):
                row["raw"] = v
                row["value"] = _event_label(v)
            zh = leaf_zh(k)
            if zh:
                row["zh"] = zh
            opts = dump_options(blk, k, d)
            if opts:
                row["options"] = opts
            out.append(row)
        print(json.dumps(out, ensure_ascii=False, default=str))
        return 0

    if op == "get":
        if len(sys.argv) < 3:
            die("缺路径")
        print(json.dumps({"value": get_path(d, sys.argv[2])}, ensure_ascii=False, default=str))
        return 0

    if op == "maininfo":
        # 首页「主线设置」卡要同时显示「打哪一关」和「打多少次」。分开调两次 get
        # 就要起两遍 proot（每遍好几秒），这里合成一次读，APP 端只往返一次。
        # 用 safe_get：某个键万一不在，也不该让整张卡读不出来。
        out = {
            "chapter": safe_get(d, "Main.Campaign.Name"),
            "run_count": safe_get(d, "Main.StopCondition.RunCount"),
            "stop_cond": safe_get(d, "Main.StopCondition.MapAchievement"),
            "stage_increase": safe_get(d, "Main.StopCondition.StageIncrease"),
            "oil_limit": safe_get(d, "Main.StopCondition.OilLimit"),
            "enable": safe_get(d, "Main.Scheduler.Enable"),
            "mode": safe_get(d, "Main.Campaign.Mode"),
        }
        # 首页还要一张「活动图」卡：当前是哪张活动、打这张活动的哪一关。
        # 一起带回来，APP 打开就是最终状态，不用为它再起一遍 proot。
        ev = safe_get(d, "Event.Campaign.Event") or ""
        out.update({
            "event": ev,
            "event_name": _event_label(ev),
            "event_stage": safe_get(d, "Event.Campaign.Name"),
            "event_stages": _scan_event_stages(ev),
            "event_run_count": safe_get(d, "Event.StopCondition.RunCount"),
            "event_oil_limit": safe_get(d, "Event.StopCondition.OilLimit"),
            "event_stop_cond": safe_get(d, "Event.StopCondition.MapAchievement"),
            "event_enable": safe_get(d, "Event.Scheduler.Enable"),
            "events": [{"id": f, "name": _event_label(f)} for f in EVENT_CHAPTERS],
        })
        print(json.dumps(out, ensure_ascii=False, default=str))
        return 0

    if op == "eventinfo":
        # 换活动之后关卡列表会整套变（A1~D3 ↔ T1~T6），APP 必须重新问一次。
        # 顺带把活动候选一起给回去，换活动的下拉不用再多跑一次 proot。
        ev = safe_get(d, "Event.Campaign.Event") or ""
        print(json.dumps({
            "event": ev,
            "event_name": _event_label(ev),
            "event_stage": safe_get(d, "Event.Campaign.Name"),
            "event_stages": _scan_event_stages(ev),
            "run_count": safe_get(d, "Event.StopCondition.RunCount"),
            "stop_cond": safe_get(d, "Event.StopCondition.MapAchievement"),
            "enable": safe_get(d, "Event.Scheduler.Enable"),
            "events": [{"id": f, "name": _event_label(f)} for f in EVENT_CHAPTERS],
        }, ensure_ascii=False, default=str))
        return 0

    if op == "setevent":
        # 换活动是一次原子操作：写活动名 + 把对不上的关卡自动修成新活动的第一张图，
        # 再把这套新的关卡列表一起返回。分两次调用要起两遍 proot（十几秒），
        # 而且中间那一小会儿配置是「活动对不上关卡」的必挂状态。
        if len(sys.argv) < 3:
            die("用法: setevent <活动中文名|目录名>")
        ev = event_from_label(" ".join(sys.argv[2:]))
        stages = _scan_event_stages(ev)
        if not stages:
            die("没有这个活动：%s。可用的前几个：%s"
                % (ev, ", ".join(event_label_list()[:8])))
        path = "Event.Campaign.Event"
        old, val = set_path(d, path, ev)
        note = fix_stage_on_event_change(d, path, val)
        write(d)
        out = {"ok": True, "event": val, "event_name": _event_label(val),
               "old": old,
               "event_stage": safe_get(d, "Event.Campaign.Name"),
               "event_stages": stages}
        if note:
            out["note"] = note
        print(json.dumps(out, ensure_ascii=False, default=str))
        return 0

    if op == "set":
        if len(sys.argv) < 3:
            die("用法: set <Dotted.Path> <value>")
        path = sys.argv[2]
        raw = " ".join(sys.argv[3:])
        # 「下次运行」允许不给值：留空就是「立刻运行」，由 set_path 里的
        # normalize_time 写成当前时间。别的字段留空是没有意义的，仍然报错。
        if not raw.strip() and not path.endswith("NextRun"):
            die("用法: set <Dotted.Path> <value>")
        # 活动名可能是界面上那行中文（飓风与雾霭回廊 · 20261022），
        # 写进配置前统一还原成目录名，配置里只存 event_20261022_cn 这种
        if _is_event_field(path):
            raw = event_from_label(raw)
        check_stage(d, path, raw)
        old, val = set_path(d, path, raw)
        note = fix_stage_on_event_change(d, path, val)
        write(d)
        out = {"ok": True, "path": path, "old": old, "new": val}
        if note:
            out["note"] = note
        print(json.dumps(out, ensure_ascii=False, default=str))
        return 0

    if op == "reset":
        # 一键把所有任务的「下次运行」改成现在。
        #
        # 为什么需要：换号之后进度不一样（这个号后宅没喂、周补给没领、主线停在别的图），
        # 但 alas.json 里记的还是上一个号的时间戳 —— 直接启动会一路「等到明天再说」，
        # 看起来就像什么都没跑。全改成现在，调度器下一次重读配置时就按队列顺序
        # 从头重跑一遍。
        #
        # 顺带写 hot_reload 标记：ALAS 原生在任务成功后 del_cached_property('config')
        # 会重读配置，但正在跑的任务不会中途退出。写这个标记能让它在下一个安全点
        # 收尾（alas_hot.py 打过补丁），不用重启容器、也不用重启游戏。
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        blocks = []
        for name, blk in d.items():
            if not isinstance(blk, dict):
                continue
            s = blk.get("Scheduler")
            if not isinstance(s, dict) or "NextRun" not in s:
                continue
            # Alas 块里那个 Scheduler 是调度器自己，重置它没有意义
            if str(s.get("Command", "")) == "Alas":
                continue
            s["NextRun"] = now
            blocks.append(name)

        write(d)

        # 标记写没写上是可观测的：写不进去就说明 bind 挂载有问题，APP 里要能看出来
        marked = False
        try:
            flag = os.path.join(BASE, "config", "hot_reload")
            with open(flag, "w", encoding="utf-8") as f:
                f.write(str(int(datetime.datetime.now().timestamp())))
            marked = os.path.exists(flag)
        except Exception:
            pass

        print(json.dumps({"ok": True, "now": now, "count": len(blocks),
                          "marked": marked, "blocks": blocks}, ensure_ascii=False))
        return 0

    if op == "enable":
        if len(sys.argv) < 4:
            die("用法: enable <Block> <0|1>")
        blk, flag = sys.argv[2], sys.argv[3].strip()
        if blk not in d or "Scheduler" not in d[blk]:
            die("没有这个任务块或它没有 Scheduler: " + blk)
        s = d[blk]["Scheduler"]
        s["Enable"] = flag in ("1", "true", "on")
        # 打开时把 NextRun 拉到现在，否则会等旧时间点、看起来像没生效
        if s["Enable"]:
            s["NextRun"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        write(d)
        print(json.dumps({"ok": True, "block": blk, "enable": s["Enable"],
                          "next_run": str(s.get("NextRun"))}, ensure_ascii=False))
        return 0

    die("未知操作: " + op)
    return 2


if __name__ == "__main__":
    sys.exit(main())
