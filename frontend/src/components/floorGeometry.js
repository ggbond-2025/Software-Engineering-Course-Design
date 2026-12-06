export const roomShapes = {
  square: { label: "正方形", width: 20, height: 20 },
  rectangle: { label: "长方形", width: 30, height: 20 },
};

export function outlineBounds(outline, walls) {
  const [topId, rightId] = outline.wallIds;
  const top = walls.find((wall) => wall.id === topId);
  const right = walls.find((wall) => wall.id === rightId);
  return { left: top.x1, top: top.y1, right: top.x2, bottom: right.y2 };
}

export function outlineWalls(ids, box) {
  const { left, top, right, bottom } = box;
  return [
    { id: ids[0], x1: left, y1: top, x2: right, y2: top },
    { id: ids[1], x1: right, y1: top, x2: right, y2: bottom },
    { id: ids[2], x1: right, y1: bottom, x2: left, y2: bottom },
    { id: ids[3], x1: left, y1: bottom, x2: left, y2: top },
  ];
}

export function containsPoint(box, point) {
  return box.left <= point.x && point.x <= box.right &&
    box.top <= point.y && point.y <= box.bottom;
}

export function overlaps(a, b) {
  return a.left < b.right && a.right > b.left &&
    a.top < b.bottom && a.bottom > b.top;
}

export function nearestWall(point, walls, threshold) {
  let hit = null;
  for (const wall of walls) {
    const dx = wall.x2 - wall.x1;
    const dy = wall.y2 - wall.y1;
    const squared = dx * dx + dy * dy;
    if (!squared) continue;
    const offset = Math.min(1, Math.max(0, ((point.x - wall.x1) * dx + (point.y - wall.y1) * dy) / squared));
    const distance = Math.hypot(point.x - wall.x1 - dx * offset, point.y - wall.y1 - dy * offset);
    if (distance <= threshold && (!hit || distance < hit.distance)) hit = { wallId: wall.id, offset, distance };
  }
  return hit;
}
