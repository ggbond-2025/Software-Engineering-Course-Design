export function eligibleDevice(device) {
  return Boolean(device?.placed && device.mapping);
}

export function candidateLabel(device, rooms = []) {
  const room = rooms.find((entry) => entry.roomId === device.roomId);
  const status = !device.online ? "离线" : !device.ready ? "待核实" : null;
  return [device.name, room?.name, device.note, status].filter(Boolean).join(" · ");
}

export function unavailableDeviceReason(device, roomId = null) {
  if (!device) return "设备已移除";
  if (!device.placed) return "已收回台账";
  if (roomId !== null && device.roomId !== roomId) return "已移出本房间";
  if (!device.mapping) return "未接入网关";
  if (!device.enabled) return "已停用";
  return "不支持所需能力";
}
