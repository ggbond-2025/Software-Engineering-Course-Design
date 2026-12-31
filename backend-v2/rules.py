"""The same typed rule is used for the editor, previews, imports and scheduler."""
from datetime import date
from typing import Literal
from pydantic import Field
from base import Input, require
from catalog import CAPS, check, valid

Mode = Literal["日常","离家","夜晚","度假"]
Value = str | bool | int | float
MODES = ("日常","离家","夜晚","度假")
OPS = {"eq":"等于","ne":"不等于","gt":"高于","lt":"低于","ge":"至少","le":"至多",
       "in":"在区间内","out":"在区间外"}


class Condition(Input):
    source: str
    key: str
    op: Literal["eq","ne","gt","lt","ge","le","in","out"]
    value: Value
    upper: float | None = None


class Action(Input):
    adaptive: bool = Field(default=False,strict=True,exclude_if=lambda v:not v)
    delay: int = Field(default=0,ge=0,le=86400,strict=True,exclude_if=lambda v:not v)
    device: str
    values: dict[str,Value]


class Rule(Input):
    name: str = Field(min_length=1,max_length=48)
    usage: str = Field(default="",max_length=96)
    kind: Literal["manual","when","time","event","comfort","guard"]
    conditions: list[Condition] = Field(default=[],max_length=20)
    trigger: Condition | None = None
    any: bool = False
    hold: int = Field(default=0,ge=0,le=86400)
    wait: int = Field(default=0,ge=0,le=86400)
    at: str = Field(default="20:00",pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")
    date: str = ""
    days: list[int] = [0,1,2,3,4,5,6]
    countdown: int = Field(default=0,ge=0,le=604800)
    actions: list[Action] = Field(default=[],max_length=64)
    mode: Mode | None = None
    priority: int = Field(default=1,ge=0,le=2)
    takeover: Literal["hour","clear"] = "hour"
    seasonal: bool = True
    ac: str = ""
    sensor: str = ""
    low: int = Field(default=22,ge=16,le=29)
    high: int = Field(default=26,ge=17,le=30)

    def operands(self):
        return ([self.trigger] if self.trigger else []) + self.conditions

    def targets(self):
        return [a.device for a in self.actions]+([self.ac] if self.ac else [])

    def validate_for(self, ctx):
        require(self.kind!="when" or self.conditions,"请设置运行条件")
        require(bool(self.trigger)==(self.kind in ("event","guard")),"请设置触发事件")
        if self.kind=="time":
            require(self.takeover=="hour","时间计划请使用限时接管")
            if self.date:
                try:
                    date.fromisoformat(self.date)
                except ValueError:
                    require(False,"日期无效")
            require(self.date or self.countdown or self.days and set(self.days)<=set(range(7)),"请选择执行日")
        for c in self.operands():
            cap=CAPS.get(c.key)
            if c.source=="home":
                require(c.key=="mode" and c.value in MODES and c.op in ("eq","ne"),"家庭模式有误")
                continue
            if c.source in ctx.rooms:
                require(c.key in ("air","humidity"),"房间仅提供温湿度")
            else:
                d=ctx.devices.get(c.source)
                require(d and c.key in d["keys"] and cap["mode"]!="action","测点或设备不可用")
            require(valid(c.key,c.value),"比较值有误")
            require(cap["min"] is not None or c.op in ("eq","ne"),"比较方式有误")
            if c.op in ("in","out"):
                require(c.upper is not None and c.value<c.upper<=cap["max"],"区间上限有误")
        if self.kind=="comfort":
            require(ctx.devices.get(self.ac,{}).get("kind")=="airConditioner" and self.low<self.high,
                    "请选择空调和有效温区")
            require(self.sensor in ctx.rooms or "air" in ctx.devices.get(self.sensor,{}).get("keys",[]),
                    "请选择室温来源")
            require(not self.actions and not self.mode,"调节动作由温区决定")
        else:
            require(not self.ac and not self.sensor,"非温控规则无需温区")
        if self.kind=="guard":
            require(self.trigger.key=="people" and self.trigger.op=="eq" and self.trigger.value==0
                    and not self.conditions and self.mode in (None,"离家"),"守护需要全屋无人")
        require(self.kind in ("guard","comfort") or self.actions or self.mode,"请添加动作")
        require(len(self.targets())==len(set(self.targets())),"请将同一设备的动作放在一起")
        for a in self.actions:
            require(a.device in ctx.devices,"目标设备不存在")
            if a.adaptive:
                require(self.kind=="manual" and ctx.devices[a.device]["kind"]=="airConditioner"
                        and not a.delay and a.values=={"power":True},"季节温控仅用于手动场景中的即时空调动作")
            check(ctx.devices[a.device]["kind"],a.values)
            if self.kind=="guard":
                require(not a.delay,"离家守护不支持延时，请使用场景")
                require(a.values=={"power":False},"守护仅允许关闭勾选的设备")

    def allowed(self, devices):
        return (self.kind=="manual" and not self.mode
                and all(devices.get(d,{}).get("level")==2 for d in self.targets())
                and all(c.source in devices or c.source=="home" for c in self.conditions))


def show(v):
    return "未知" if v is None else ("是" if v else "否") if type(v) is bool else str(v)


def compare(ctx,c,assume=None):
    v=ctx.read(c.source,c.key)
    if assume is not None:
        require(assume in MODES if c.key=="mode" else valid(c.key,assume),"假设值有误")
        v=assume
    a=c.value
    if v is None:
        ok=None
    elif c.op in ("in","out"):
        ok=(a<=v<=c.upper)==(c.op=="in")
    else:
        ok={"eq":v==a,"ne":v!=a,"ge":v>=a,"le":v<=a,"gt":v>a,"lt":v<a}[c.op]
    cap=CAPS.get(c.key,{"name":"模式","unit":""})
    target=show(a)+(" – "+show(c.upper) if c.op in ("in","out") else "")
    label=ctx.label(c.source)+" · "+cap["name"]+" "+show(v)+cap["unit"]+" "+OPS[c.op]+" "+target
    return ok,label+"　"+("数据不可用" if ok is None else "符合" if ok else "未满足")


def evaluate(ctx,r,assume=None):
    checks=[]
    event=True
    if r.trigger:
        event,text=compare(ctx,r.trigger,(assume or {}).get("trigger"))
        checks.append("事件 · "+text)
    tests=[]
    for i,c in enumerate(r.conditions):
        ok,text=compare(ctx,c,(assume or {}).get(str(i)))
        tests.append(ok)
        checks.append(text)
    if not tests:
        ready=True
    elif r.any:
        ready=True if True in tests else None if None in tests else False
    else:
        ready=False if False in tests else None if None in tests else True
    return event,ready,checks


def require_unused(db,home,ref):
    for item in db.rows("SELECT spec FROM rules WHERE home=?",home):
        r=Rule.model_validate_json(item["spec"])
        refs=r.targets()+[c.source for c in r.operands()]+[r.sensor]
        require(ref not in refs,"请先调整关联规则「"+r.name+"」",409)
