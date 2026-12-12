export function capabilityLabel(registry, key) {
  if (key === "power") return "开关";
  return registry?.[key]?.label ?? "设备属性";
}

export function capabilityValue(value, unit) {
  if (value === undefined) return "尚无回报";
  if (typeof value === "boolean") return value ? "开启" : "关闭";
  return String(value) + (unit || "");
}

export function mismatchMessage(values, actual, registry) {
  const differences = [];
  for (const [key, target] of Object.entries(values ?? {})) {
    if (actual?.[key] === target) continue;
    const unit = registry?.[key]?.unit;
    differences.push(capabilityLabel(registry, key) + "目标 " + capabilityValue(target, unit) +
      "，实际 " + capabilityValue(actual?.[key], unit));
  }
  return "已记录实际状态，未达到目标" + (differences.length ? " · " + differences.join("，") : "");
}
