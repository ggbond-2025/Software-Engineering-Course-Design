"""Resolve an occasion to authorized, saved scenes, then wait for the user's choice."""
import re
from threading import Lock
from time import monotonic

from base import require
from db import ident
import keeper_commands as commands
from scene_usage import available, occasions, topics

# A follow-up selects only an option that was actually offered. No second model
# inference, client-supplied actions or positional lookup against a changed list.
_menus = {}
_lock = Lock()


def in_scope(v,item,rooms):
    if rooms is None:
        return True
    rule = item["rule"]
    devices = {d["id"] for d in v["devices"] if d["room"] in rooms}
    return not rule["mode"] and all(a["device"] in devices for a in rule["actions"])


def matches(v,q,intent,rooms,goals):
    terms = set(topics(q)) | set(goals)
    pick = intent.text if intent and intent.intent=="场景" else ""
    for item in available(v):
        if not in_scope(v,item,rooms):
            continue
        name = commands.compact(item["name"])
        declared = occasions(item)
        direct = any(len(s)>1 and s in q for s in [name,*map(commands.compact,item.get("uses",[]))])
        semantic = pick and pick in (item["id"],item["name"],"运行"+item["name"])
        if direct or terms.intersection(declared) or (semantic and not terms):
            yield item


def menu(v,items,question,sleep_targets=None,notes=(),origin=""):
    sleep = sleep_targets is not None
    options = []
    names = {d["id"]:d["name"] for d in v["devices"]}
    individual = []
    for item in items:
        rule = item["rule"]
        parts = [names[a["device"]] for a in rule["actions"]]
        if rule["mode"]:
            parts.append("切换至"+rule["mode"]+"模式")
        if rule["conditions"]:
            parts.append("执行前检查条件")
        options.append(dict(key="scene:"+item["id"],name=item["name"],label=f'运行「{item["name"]}」场景',
                            detail="、".join(parts)))
        if not sleep and rule["actions"]:
            key = "devices" if len(items)==1 else "devices:"+item["id"]
            label = "单独调整设备" if len(items)==1 else f'单独调整「{item["name"]}」的设备'
            individual.append(dict(key=key,label=label,detail=f'可选 {len(rule["actions"])} 台设备，保持家庭模式不变'))
    if sleep_targets:
        individual.append(dict(key="devices",label="单独调整设备",
                               detail=f'可选 {len(sleep_targets)} 台设备，保持家庭模式不变'))
    options.extend(individual)
    if not options:
        return None
    if not items:
        prompt = "目前没有可运行的睡前场景。要自己选择设备吗？"
    elif not individual:
        prompt = "要预览已有的场景吗？"
    else:
        prompt = "想用已有的睡前场景，还是自己选设备？" if sleep else "要运行已有场景，还是单独选择设备？"
    token = ident()
    now = monotonic()
    with _lock:
        while _menus and (len(_menus)>=256 or next(iter(_menus.values()))[0]<=now):
            del _menus[next(iter(_menus))]
        _menus[token] = (now+120,v["uid"],v["houseId"],question,sleep,origin,
                         {i["id"]:i["rule"] for i in items},{o["key"] for o in options})
    reply = dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[],
                 answer="\n".join([prompt,"先看方案，确认后才会执行。",*notes[:1]]),
                 sceneOptions=options,sceneMenu=token)
    if sleep:
        reply["sleepOptions"]=options
    return reply


EXCLUSION = re.compile(r"(.+?),?(?:但是|不过|但)?(?:先)?(?:别动|不要动|不用动|别碰)([^,、]+)")


def except_devices(v,match):
    """Narrow a known occasion to a server-enforced subset without changing home mode."""
    q,keep=match.groups()
    response=dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    base=re.sub(r"^(?:我|现在|想要|想|准备|要|请|帮我|运行|执行|启动)+","",q).removesuffix("场景")
    recognized=any(base in [s["name"],*s.get("uses",[])] for s in available(v))
    if not recognized and not re.fullmatch(r"看(?:一?部|个|场)?电影|追剧|看书|阅读|睡觉了?|休息了?|回家|离家",base):
        return dict(response,answer="我会保持设备现状。请说明要运行的场景和需要排除的设备。")
    items=list(matches(v,base,None,None,()))
    if len(items)!=1:
        return dict(response,answer="无法唯一确定场景。请说出具体场景名和要保留的设备。")
    try:
        untouched=commands.resolve(v,keep,"",True)
        excluded=tuple(d["id"] for d in untouched)
        if not any(a["device"] in excluded for a in items[0]["rule"]["actions"]):
            return dict(response,answer="这个场景不含你提到的设备，请核对后再运行。")
        return individual_preview(v,items[0],excluded=excluded,keep=keep)
    except commands.Clarify as exc:
        return dict(response,answer=str(exc))


def individual_preview(v,item,origin="",excluded=(),keep=""):
    action=commands.scene_plan(v,item,individual=True,excluded=excluded)
    action.origin=origin
    preview=commands.confirmable(v,"","",action)
    preview["selected"]=[t["id"] for t in action.targets if t["before"]!=t["values"]]
    notes=[f'从「{item["name"]}」中选择要调整的设备。家庭模式保持不变。']
    if keep:
        notes.append(f"已排除{keep}，本次不会操作。")
    if len(preview["selected"])<len(action.targets):
        notes.append("已符合目标的设备默认不勾选。")
    if item["rule"]["conditions"]:
        notes.append("确认时仍会检查原场景条件。")
    preview["answer"]="\n".join(notes+preview["answer"].splitlines()[1:])
    preview["confirmLabel"]="确认调整"
    return preview


def choose(v,token,key):
    with _lock:
        entry = _menus.get(token)
        require(entry and entry[0]>monotonic() and entry[1:3]==(v["uid"],v["houseId"])
                and key in entry[-1],"选项已过期或不可用，请重新提问。",409)
        del _menus[token]
    _,_,_,question,sleep,origin,rules,_ = entry
    if origin:
        require(any(t["key"]==origin for t in v["keeper"]["advice"]),
                "当前环境或建议已变化，请重新查看。",409)
    if sleep:
        from keeper_planner import propose
        if key.startswith("scene:"):
            rid=key.split(":",1)[1]
            require(any(i["id"]==rid and i["rule"]==rules[rid] for i in available(v)),
                    "场景已变化，请重新选择。",409)
        preview=propose(v,question,"",None,key)
        require(preview and preview.get("ticket"),"睡前方案已变化，请重新提问。",409)
        return preview
    individual = key.startswith("devices")
    rid = key.split(":",1)[1] if ":" in key else next(iter(rules))
    item = next((i for i in available(v) if i["id"]==rid),None)
    rooms,_ = commands.room_scope(v,commands.compact(question))
    require(item and item["rule"]==rules[rid] and in_scope(v,item,rooms),
            "场景、设备或权限已变化，请重新选择。",409)
    try:
        if individual:
            return individual_preview(v,item,origin)
        action=commands.scene_plan(v,item)
    except commands.Clarify as exc:
        require(False,str(exc),409)
    action.origin=origin
    return commands.confirmable(v,"","",action)
