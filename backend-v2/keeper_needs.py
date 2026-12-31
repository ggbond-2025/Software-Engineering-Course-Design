"""Describe household needs using goals and authorized room capabilities, never model-supplied actions."""
from dataclasses import dataclass
import re
import climate

from catalog import LIGHTS
from departure import uncertain
from scene_usage import topics

# Primary capabilities are grounded in the device catalog. A sensor, plug or
# purifier cannot substitute for a window actuator or an exhaust fan.
CAPABILITIES = {
    "降温": ("airConditioner",), "升温": ("airConditioner",), "除湿": ("airConditioner",),
    "换气": ("exhaustFan",), "净化": ("purifier",), "遮阳": ("curtain",),
    "安静": ("tv","speaker"), "调亮": LIGHTS, "柔光": LIGHTS,
    "阅读": LIGHTS, "学习": LIGHTS, "办公": LIGHTS, "会议": LIGHTS,
    "观影": ("tv",), "音乐": ("speaker",), "清洁": ("robotVacuum",),
}
ACTIVITIES = {"阅读","学习","办公","会议","观影","音乐","清洁"}
WORK = {"阅读","学习","办公","会议"}
WHOLE = re.compile(r"全屋|全家(?:里)?|整(?:个|套)(?:家|房子|屋子)|(?:每个|所有的?|各个|全部的?)(?:房间|屋子)|整个住宅|家里到处")


def usable(d):
    return d["level"]==2 and not uncertain(d)


def inventory(v):
    """Recompute with each snapshot so offline devices and revoked grants disappear."""
    result={}
    for room in v["rooms"]:
        kinds={d["kind"] for d in v["devices"] if d["room"]==room["id"] and usable(d)}
        result[room["id"]]={g for g,types in CAPABILITIES.items() if kinds.intersection(types)}
    return result


def model_context(v):
    names={r["id"]:r["name"] for r in v["rooms"]}
    return {names[rid]:"、".join(sorted(goals)) for rid,goals in inventory(v).items() if goals}


def comfort(v,d):
    entries=[i for i in v["rules"] if i["rule"] and i["rule"]["kind"]=="comfort"
             and i["rule"]["ac"]==d["id"]]
    return max(entries,key=lambda i:(i["enabled"],i["status"]=="调节中"),default=None)


def climate_target(v,d,cool,current):
    item=comfort(v,d)
    target=v["keeper"].get("presets",{}).get(d["id"],{}).get("target")
    if target is not None and (current is None or (target<current if cool else target>current)):
        return target,"个人偏好"
    if item and item["enabled"] and item["rule"]["sensor"] in (d["room"],d["id"]):
        r=item["rule"]
        if (r.get("seasonal",True) and current is not None and v.get("clock",{}).get("outdoor") is not None):
            humidity=v["environment"].get(d["room"],{}).get("humidity",{}).get("value")
            target,note=climate.setpoint(climate.month(v),current,v["clock"]["outdoor"],humidity,cool)
            return target,note
        return (r["high"]+r["low"])//2,"温区中点"
    return (26 if cool else 22),"默认建议"


def conflict(goals):
    return ({"降温","升温"}<=set(goals) or {"调亮","柔光"}<=set(goals)
            or "柔光" in goals and WORK.intersection(goals)
            or "安静" in goals and "音乐" in goals)


@dataclass(frozen=True)
class Need:
    goals: tuple
    # None means the user has not specified a room. Empty means no matching room.
    rooms: tuple | None
    whole: bool = False
    tasks: tuple = ()

    def resolve(self,v):
        if self.rooms is not None:
            return self.rooms
        if "睡眠" in self.goals:
            return tuple(r["id"] for r in v["rooms"] if r.get("kind",r["name"]) in ("卧室","客厅"))
        capabilities=inventory(v)
        candidates={rid for rid,goals in capabilities.items() if goals.intersection(self.goals)}
        complete={rid for rid in candidates if set(self.goals)<=capabilities[rid]}
        # An existing partial solution in another room is not evidence of location.
        return tuple(sorted(complete or candidates))

    def recipe(self,ids):
        if self.tasks or len(ids)>1 and "睡眠" not in self.goals:
            return ("分区",self.tasks or tuple((rid,self.goals) for rid in ids))
        return (self.goals,tuple(sorted(ids)))

    def summary(self,v,ids):
        names={r["id"]:r["name"] for r in v["rooms"]}
        if self.tasks:
            return "，".join(names[rid]+" · "+"、".join(goals) for rid,goals in self.tasks)
        scope="全屋" if self.whole else "、".join(names[rid] for rid in ids)
        return scope+" · "+"、".join(self.goals)


def analyze(v,q,goals,local_goals):
    from keeper_commands import room_scope
    ids,_=room_scope(v,q)
    whole=bool(WHOLE.search(q))
    if whole and ids is None:
        ids={r["id"] for r in v["rooms"]}
    if ids is None:
        return Need(goals,None)
    rooms=tuple(r["id"] for r in v["rooms"] if r["id"] in ids)
    if whole and (ids!={r["id"] for r in v["rooms"]} or re.search(r"除了|以外|除外|只要|仅限",q)):
        return Need(goals,())
    if len(rooms)<2 or "睡眠" in goals:
        return Need(goals,rooms,whole)
    # Only bind different goals where the original words associate each
    # clause with a room. Do not distribute a model's combined goals blindly.
    by_room={}
    pending=set()
    for clause in re.split(r"[,，、。;；]|而且|同时|还有|以及|和|并且",q):
        loc,_=room_scope(v,clause)
        if loc:
            pending.update(loc)
        detected=local_goals(clause,None)
        if loc and len(loc)>1 and len(detected)>1 and not re.search(r"都|一起|同时",clause):
            return Need(goals,())
        if detected and pending:
            for rid in pending:
                by_room.setdefault(rid,set()).update(detected)
            pending.clear()
    if len(by_room)>1 or by_room and pending:
        if set(by_room)!=ids or set(goals)-set().union(*by_room.values()):
            return Need(goals,())
        tasks=tuple((rid,tuple(sorted(by_room[rid]))) for rid in rooms)
        if all(part==goals for _,part in tasks):
            return Need(goals,rooms,whole)
        return Need(goals,rooms,whole,tasks)
    if not whole and len(goals)>1 and set(by_room)!=ids:
        return Need(goals,())
    return Need(goals,rooms,whole)


def activity_goals(q):
    return set(topics(q)) & ACTIVITIES


def from_advice(v,rooms):
    """Group only live, unmuted proposals. Never add unrelated devices to a card."""
    locations={d["id"]:d["room"] for d in v["devices"]}
    goals={}
    keys=[]
    seen=set()
    for tip in v["keeper"].get("advice",[]):
        rid=locations.get(tip["device"])
        if rid not in rooms or not tip.get("goal") or not tip.get("values") or tip["device"] in seen:
            continue
        goals.setdefault(rid,set()).add(tip["goal"])
        keys.append(tip["key"])
        seen.add(tip["device"])
    tasks=tuple((rid,tuple(sorted(part))) for rid,part in goals.items())
    return Need(tuple(sorted(set().union(*goals.values()))),tuple(goals),tasks=tasks),tuple(keys)


def related_rules(v,tasks):
    """Expose links to existing automation without changing its schedule or conditions."""
    from scene_usage import infer
    from rules import Rule
    devices={d["id"]:d for d in v["devices"]}
    result=[]
    for item in v["rules"]:
        r=item["rule"]
        if not r or not item["enabled"] or r["kind"] in ("guard","manual"):
            continue
        if r["kind"]=="comfort":
            d=devices.get(r["ac"])
            if not d or not set(tasks.get(d["room"],())) & {"降温","升温","除湿"}:
                continue
        else:
            relevant=set()
            for a in r["actions"]:
                d=devices.get(a["device"])
                if d and usable(d):
                    relevant.update(g for g in tasks.get(d["room"],()) if d["kind"] in CAPABILITIES.get(g,()))
            if not relevant:
                continue
            rule=Rule.model_validate(r)
            if not any(relevant.intersection(topics(label)) for label in infer(rule,devices)):
                continue
        result.append(item["id"])
    return result
