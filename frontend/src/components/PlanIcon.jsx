import React, { useMemo } from "react";
import "../../../演示demo/furniture-art.js";

const art = globalThis.HabitatFurnitureArt;

export function planVisual(typeId) {
  return art.catalog[typeId];
}

export function openingCenter(opening, wall) {
  return {
    x: wall.x1 + (wall.x2 - wall.x1) * opening.offset,
    y: wall.y1 + (wall.y2 - wall.y1) * opening.offset,
  };
}

export function planFootprint(entry, type, storedPosition, activeLayout, sampleIds) {
  const artId = entry.isReference ? entry.typeId : type?.images[0].slice("builtin/".length);
  const size = ((entry.isReference || sampleIds.has(entry.itemId)) ? planVisual(artId)?.size : type?.size) ?? type?.size ?? [0.76, 0.58];
  const opening = activeLayout.openings.find((row) => row.id === storedPosition.openingId);
  const wall = opening && activeLayout.walls.find((row) => row.id === opening.wallId);
  let position = storedPosition;
  if (wall && !entry.isReference) {
    const anchor = openingCenter(opening, wall);
    position = { ...storedPosition, x: storedPosition.x + anchor.x - Math.round(anchor.x),
      y: storedPosition.y + anchor.y - Math.round(anchor.y) };
  }
  const scale = (position.iconScale ?? 100) / 100;
  const iconWidth = Math.min(200, (opening?.width ?? size[0] / 0.2) * scale);
  const iconHeight = Math.min(200, size[1] / 0.2 * scale);
  return { artId, position, iconWidth, iconHeight };
}

export function PlanIcon({ typeId, width, height, state }) {
  // Use the same footprint and artwork as the Demo canvas, with enough pixels for zoom.
  const visualState = JSON.stringify(state ?? {});
  const source = useMemo(() => {
    const type = planVisual(typeId);
    if (!type) return null;
    const canvas = document.createElement("canvas");
    const density = Math.min(12, 1020 / Math.max(width, height));
    canvas.width = Math.max(4, Math.ceil(width * density));
    canvas.height = Math.max(4, Math.ceil(height * density));
    const ctx = canvas.getContext("2d");
    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.scale(canvas.width / (width * 6), canvas.height / (height * 6));
    art.paint(ctx, type, typeId, width * 6, height * 6, { ...type.defaults, ...JSON.parse(visualState) });
    return canvas.toDataURL();
  }, [typeId, width, height, visualState]);
  if (!source) return null;
  return <image href={source} x={-width / 2} y={-height / 2}
    width={width} height={height} preserveAspectRatio="none" data-art={typeId} />;
}

export function lampGlowColor(temperature) {
  return "rgb(" + art.lampColor(temperature) + ")";
}
