"""Shared device contract. Temperature here is lamp colour temperature in K."""
import json
from pydantic import model_validator
from db import ROOT
from base import Input

LAMP = json.loads((ROOT / "definitions/lamp.json").read_text(encoding="utf8"))
CAPS = LAMP["capabilities"]


class Lamp(Input):
    power: bool | None = None
    brightness: int | None = None
    temperature: int | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_values(cls, values):
        if not isinstance(values, dict) or not values:
            raise ValueError("请指定设备操作")
        for key, value in values.items():
            spec = CAPS.get(key)
            if not spec or (spec["type"] == "boolean" and type(value) is not bool):
                raise ValueError(key)
            if spec["type"] == "integer" and (type(value) is not int or not spec["min"] <= value <= spec["max"]):
                raise ValueError(key)
        return values

    def changes(self):
        return self.model_dump(exclude_unset=True)

    def describe(self):
        return "、".join(("打开" if v else "关闭") if k == "power" else
                        f"{CAPS[k]['name']} {v}{CAPS[k]['unit']}" for k, v in self.changes().items())
