export const roomShapes = {
  square: { label: "正方形", width: 20, height: 20 },
  rectangle: { label: "长方形", width: 30, height: 20 },
};

export function closedPoints(sides) {
  const edges = sides.map(({ x1, y1, x2, y2 }) => [{ x: x1, y: y1 }, { x: x2, y: y2 }]);
  if (!edges.length) return [];
  const equal = (a, b) => a.x === b.x && a.y === b.y;
  for (const ends of [edges[0], [...edges[0]].reverse()]) {
    const points = [...ends];
    for (const [from, to] of edges.slice(1)) {
      if (equal(points.at(-1), from)) points.push(to);
      else if (equal(points.at(-1), to)) points.push(from);
      else break;
    }
    if (points.length === sides.length + 1 && equal(points[0], points.at(-1))) return points.slice(0, -1);
  }
  return [];
}

export function outlineShape(outline, walls) {
  const sides = outline.wallIds.map((id) => walls.find((wall) => wall.id === id));
  const points = closedPoints(sides);
  const yLevels = [...new Set(points.map((point) => point.y))].sort((a, b) => a - b);
  const tiles = [];
  for (let index = 1; index < yLevels.length; index++) {
    const top = yLevels[index - 1], bottom = yLevels[index];
    const middle = (top + bottom) / 2;
    const crossings = sides.filter((wall) => Math.min(wall.y1, wall.y2) < middle && middle < Math.max(wall.y1, wall.y2))
      .map((wall) => wall.x1).sort((a, b) => a - b);
    for (let index = 1; index < crossings.length; index += 2) {
      tiles.push({ left: crossings[index - 1], right: crossings[index], top, bottom });
    }
  }
  return {
    points, tiles,
    box: { left: Math.min(...points.map((p) => p.x)), right: Math.max(...points.map((p) => p.x)),
      top: yLevels[0], bottom: yLevels.at(-1) },
    area: tiles.reduce((sum, tile) => sum + (tile.right - tile.left) * (tile.bottom - tile.top), 0),
  };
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
    if (wall.outlineOnly) continue;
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
