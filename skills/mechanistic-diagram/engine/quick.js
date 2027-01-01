// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
// Layout and drawing for quick.py: measures the case in its own fonts, lays it out with elkjs several ways,
// keeps the drawing whose text is largest on A4, and leaves it in the page as JSON.
const FS = 14, LH = 18, TAG = 13, PAD = 9, BAND = 38, MARGIN = 12, ROW = 24, GAP = 7
const PAGES = { portrait: [538.6, 785.2], landscape: [785.2, 538.6] }   // A4 inside 10 mm margins, in pt
const MAX_SCALE = 0.86                                                  // body text stops growing at 12 pt
const KEY_ARROWS = { stim: "Causes or leads to", req: "Is needed for", inh: "Blocks or reduces", excl: "Argues against" }
const pen = document.createElement("canvas").getContext("2d")
const esc = s => s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c])
const num = v => +v.toFixed(1)
let D, T, SANS, MONO

function width(s, size = FS, weight = 500, family = SANS) {
  pen.font = `${weight} ${size}px ${family}`
  return pen.measureText(s).width
}
function wrap(text, max, weight, size = FS, family = SANS) {
  const out = [""]
  for (const word of text.split(" ")) {
    const line = (out.at(-1) + " " + word).trim()
    if (out.at(-1) && width(line, size, weight, family) > max) out.push(word); else out[out.length - 1] = line
  }
  return out
}
// the narrowest box that needs no extra line, so lines come out even and no word is left alone
function sizeBox(b, max) {
  const weight = b.flags.includes("key") ? 700 : 500, flags = b.flags.filter(f => f !== "key").map(f => f.replace("_", " "))
  const tagWeight = flags.length ? 700 : 500, tags = wrap([D.names[b.role], ...flags].join(" · "), 147, tagWeight, TAG)
  const tagWidth = Math.max(...tags.map(l => TAG + 5 + width(l, TAG, tagWeight)))
  let w = Math.max(max, tagWidth)
  const k = wrap(b.text, w, weight).length
  while (w > 60 && wrap(b.text, w - 4, weight).length === k) w -= 4
  const lines = wrap(b.text, w, weight), why = b.why ? wrap(b.why, w, 500, TAG) : []
  const inner = Math.max(tagWidth, ...lines.map(l => width(l, FS, weight)), ...why.map(l => width(l, TAG)))
  return { ...b, weight, lines, why, tags, tagWeight, w: Math.ceil(inner) + 2 * PAD, h: 2 * PAD + LH * (tags.length + k + why.length) - 5 + (why.length ? GAP : 0) }
}
async function layout(max, dir, seed, even) {
  const stages = D.stages.map((s, i) => ({ ...s, n: i + 1, tw: 24 + width(s.title, FS, 700, MONO), boxes: s.boxes.map(b => sizeBox(b, max)) }))
  if (even) for (const s of stages) { const w = Math.max(...s.boxes.map(b => b.w)); for (const b of s.boxes) b.w = w }
  const space = {   // given to every stage as well: elk does not pass spacing down
    "elk.spacing.nodeNode": "18", "elk.layered.spacing.nodeNodeBetweenLayers": "28", "elk.layered.spacing.edgeNodeBetweenLayers": "15",
    "elk.layered.spacing.edgeEdgeBetweenLayers": "9", "elk.spacing.edgeNode": "12",
  }
  const g = await new ELK().layout({
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": dir, "elk.edgeRouting": "ORTHOGONAL", "elk.hierarchyHandling": "INCLUDE_CHILDREN",
      "elk.padding": "[top=0,left=0,bottom=0,right=0]", ...space,
      "elk.layered.thoroughness": "30", "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
      "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES", "elk.randomSeed": String(seed),
      "elk.json.edgeCoords": "ROOT", "elk.json.shapeCoords": "ROOT",
    },
    children: stages.map(s => ({
      id: "stage " + s.n,
      layoutOptions: { ...space, "elk.padding": `[top=${BAND},left=${MARGIN},bottom=${MARGIN},right=${MARGIN}]`,
        "elk.nodeSize.constraints": "MINIMUM_SIZE", "elk.nodeSize.minimum": `(${s.tw + 24},60)` },
      children: s.boxes.map(b => ({ id: b.id, width: b.w, height: b.h })),
    })),
    edges: D.arrows.map((e, i) => ({
      id: "arrow " + i, sources: [e.a], targets: [e.b],
      labels: e.label ? [{ text: e.label, width: width(e.label, TAG) + 8, height: 18, layoutOptions: { "elk.edgeLabels.inline": "true" } }] : [],
    })),
  })
  stages.forEach((s, i) => {
    Object.assign(s, rect(g.children[i]))
    s.boxes.forEach((b, j) => Object.assign(b, rect(g.children[i].children[j])))
  })
  const arrows = g.edges.map((e, i) => ({ ...D.arrows[i], pts: straight(e.sections[0]), tag: e.labels?.[0] }))
  const fig = { stages, arrows, w: g.width, h: g.height, hits: [] }
  // a later stage above an earlier one in the same column reads in the wrong order
  fig.disorder = stages.filter((s, i) => stages.slice(0, i).some(e => e.x < s.x + s.w && s.x < e.x + e.w && s.y < e.y)).length
  fig.crossings = countCrossings(arrows)
  for (const s of stages) placeTitle(s, fig)
  for (const e of arrows) for (const b of stages.flatMap(s => s.boxes))
    if (b.id !== e.a && b.id !== e.b && segments(e.pts).some(s => cuts(s, b))) fig.hits.push([e.line, `the arrow runs through ${b.id}`])
  return fig
}
const rect = c => ({ x: c.x, y: c.y, w: c.width, h: c.height })
// elk leaves steps of a pixel or less where an arrow enters a stage, and a small one before a head: level them
function straight(s) {
  const p = [s.startPoint, ...(s.bendPoints || []), s.endPoint].map(q => ({ ...q }))
  for (let i = 1; i < p.length; i++)
    if (Math.abs(p[i].x - p[i - 1].x) < Math.abs(p[i].y - p[i - 1].y)) p[i].x = p[i - 1].x; else p[i].y = p[i - 1].y
  const corners = p => p.filter((q, i) => !i || i === p.length - 1 || !["x", "y"].some(k => p[i - 1][k] === q[k] && q[k] === p[i + 1][k]))
  const out = corners(p), [c, b, a] = out.slice(-3)
  if (out.length > 3) for (const k of ["x", "y"]) if (a[k] === b[k] && Math.abs(b[k] - c[k]) < 8) a[k] = b[k] = c[k]
  return corners(out)
}
const segments = p => p.slice(1).map((b, i) => ({ x: Math.min(p[i].x, b.x), y: Math.min(p[i].y, b.y), w: Math.abs(p[i].x - b.x), h: Math.abs(p[i].y - b.y) }))
const cuts = (a, b, m = 0) => a.x < b.x + b.w + m && a.x + a.w > b.x - m && a.y < b.y + b.h + m && a.y + a.h > b.y - m
function countCrossings(arrows) {
  const all = arrows.map(e => segments(e.pts))
  let n = 0
  all.forEach((one, i) => all.slice(i + 1).forEach(two => one.forEach(s => two.forEach(t => { if ((s.w > 0) !== (t.w > 0) && cuts(s, t)) n++ }))))
  return n
}
// the first place in the title band, from the left, that no arrow passes
function placeTitle(s, fig) {
  const band = { x: s.x, y: s.y + 4, w: s.w, h: BAND - 8 }
  const busy = [...fig.arrows.flatMap(e => segments(e.pts)), ...fig.arrows.filter(e => e.tag).map(e => rect(e.tag))].filter(q => cuts(q, band))
  s.tx = [s.x + MARGIN, ...busy.map(q => q.x + q.w + 10).sort((a, b) => a - b)]
    .find(x => x >= s.x + 8 && x + s.tw <= s.x + s.w - 6 && !busy.some(q => cuts(q, { x, y: band.y, w: s.tw, h: band.h }, 6)))
  if (s.tx === undefined) { s.tx = s.x + MARGIN; fig.hits.push([s.line, `an arrow runs through the title of stage ${s.n}; shorten the title`]) }
}
// key rows for the roles, arrows and marks that occur, in columns across w
function key(w) {
  const on = new Set(D.stages.flatMap(s => s.boxes.map(b => b.role))), used = new Set(D.arrows.map(e => e.kind))
  const items = [...Object.keys(D.names).filter(r => on.has(r)).map(r => ({ role: r, text: D.names[r] })),
    ...Object.keys(KEY_ARROWS).filter(k => used.has(k)).map(k => ({ kind: k, text: KEY_ARROWS[k] }))]
  if (D.stages.some(s => s.boxes.some(b => b.flags.includes("key")))) items.push({ bold: true, text: "Key step" })
  if (D.stages.some(s => s.boxes.some(b => /[↑↓]/.test(b.text)))) items.push({ lab: true, text: "Above or below normal" })
  const col = Math.ceil(Math.max(...items.map(i => 46 + width(i.text, TAG))) + 16)
  const cols = Math.max(1, Math.min(items.length, Math.floor((w - 16) / col))), rows = Math.ceil(items.length / cols)
  return { items, col, rows, w: Math.max(w, cols * col + 16), h: rows * ROW + 36 }
}
// title on top, key below or beside, whichever leaves larger text, on the better of the two pages
function compose(fig) {
  let best
  for (const beside of [false, true]) {
    const k = key(beside ? 0 : Math.max(fig.w, 420)), w = beside ? fig.w + 20 + k.w : Math.max(fig.w, k.w)
    const title = wrap(D.title, w, 700, 20, MONO), top = title.length * 26 + 10
    const h = top + (beside ? Math.max(fig.h, k.h) : fig.h + 18 + k.h)
    for (const [page, [pw, ph]] of Object.entries(PAGES)) {
      const scale = Math.min(pw / (w + 4), ph / (h + 4), MAX_SCALE)
      if (!best || scale > best.scale + 1e-6) best = { ...fig, page, scale, title, top, key: { ...k, x: beside ? fig.w + 20 : 0, y: beside ? top : top + fig.h + 18 }, w: w + 4, h: h + 4 }
    }
  }
  best.pt = best.scale * TAG
  return best
}
const text = (s, x, y, o = {}) => `<text x="${num(x)}" y="${num(y)}" font-size="${o.size || FS}" font-weight="${o.weight || 500}" fill="${o.fill || T.ink}"${
  o.mono ? ` font-family="${esc(MONO)}"` : ""} textLength="${num(width(s, o.size, o.weight, o.mono ? MONO : SANS))}" lengthAdjust="spacingAndGlyphs">${
  esc(s).replace(/[↑↓]/g, c => `<tspan fill="${D.lab[c]}" stroke="${D.lab[c]}">${c}</tspan>`)}</text>`
const icon = (role, x, y, size) => `<path d="${D.icons[role]}" fill="${T.roles[role][2]}" transform="translate(${num(x)} ${num(y)}) scale(${size / 24})"/>`
const frame = (r, role, bold, w = 7) => { const [fill, stroke] = T.roles[role]
  return `<rect x="${num(r.x)}" y="${num(r.y)}" width="${num(r.w)}" height="${num(r.h)}" rx="${w}" fill="${fill}" stroke="${stroke}" stroke-width="${bold ? 2.6 : 1.5}"${role === "anat" ? ' stroke-dasharray="6 3.5"' : ""}/>` }
const panel = (r, fill, stroke) => `<rect x="${num(r.x)}" y="${num(r.y)}" width="${num(r.w)}" height="${num(r.h)}" rx="10" fill="${fill}" stroke="${stroke}"/>`
function arrow(pts, kind) {
  const [colour, dash, head] = T.edges[kind], p = pts.map(q => ({ ...q })), end = p.at(-1), from = p.at(-2)
  const back = head === "tee" ? 5 : 10, len = Math.hypot(end.x - from.x, end.y - from.y) || 1
  const ux = (end.x - from.x) / len, uy = (end.y - from.y) / len
  end.x -= ux * back; end.y -= uy * back
  let d = `M${num(p[0].x)} ${num(p[0].y)}`
  for (let i = 1; i < p.length; i++) {
    const a = p[i - 1], b = p[i], c = p[i + 1], l1 = Math.hypot(b.x - a.x, b.y - a.y) || 1
    const l2 = c ? Math.hypot(c.x - b.x, c.y - b.y) || 1 : 0, r = Math.min(6, l1 / 2, l2 / 2)
    d += `L${num(b.x - (b.x - a.x) / l1 * r)} ${num(b.y - (b.y - a.y) / l1 * r)}`
    if (c) d += `Q${num(b.x)} ${num(b.y)} ${num(b.x + (c.x - b.x) / l2 * r)} ${num(b.y + (c.y - b.y) / l2 * r)}`
  }
  const at = (along, side) => `${num(end.x + ux * along - uy * side)} ${num(end.y + uy * along + ux * side)}`
  const tip = head === "tee" ? `<path d="M${at(0, -7)}L${at(0, 7)}" stroke="${colour}" stroke-width="3"/>` : `<path d="M${at(0, -4.5)}L${at(8, 0)}L${at(0, 4.5)}z" fill="${colour}"/>`
  const line = dash ? ` stroke-dasharray="${dash === true ? "5 3.5" : dash}"${dash === true ? "" : ' stroke-linecap="round"'}` : ""
  return `<path d="${d}" fill="none" stroke="${colour}" stroke-width="1.6"${line}/>${tip}`
}
function box(b) {
  const x = b.x + PAD, out = [`<title>Source: ${esc(b.source)}</title>`, frame(b, b.role, b.weight === 700), icon(b.role, x - 1, b.y + PAD - 2, TAG + 2),
    ...b.tags.map((l, i) => text(l, x + TAG + 5, b.y + PAD + 10 + LH * i, { size: TAG, weight: b.tagWeight, fill: T.roles[b.role][2] }))]
  b.lines.forEach((l, i) => out.push(text(l, x, b.y + PAD + 10 + LH * (b.tags.length + i), { weight: b.weight, fill: T.roles[b.role][2] })))
  const y = b.y + PAD + 10 + LH * (b.tags.length + b.lines.length) + GAP   // the reason of a flag, under a thin rule
  if (b.why.length) out.push(`<path d="M${num(x)} ${num(y - 15)}H${num(b.x + b.w - PAD)}" stroke="${T.roles[b.role][1]}"/>`)
  b.why.forEach((l, i) => out.push(text(l, x, y + LH * i, { size: TAG, fill: T.roles[b.role][2] })))
  return `<g class="box">${out.join("")}</g>`
}
function keySvg(k) {
  const out = [panel(k, T.key_fill, T.key_stroke), text("KEY", k.x + 12, k.y + 20, { weight: 700, mono: true })]
  k.items.forEach((it, i) => {
    const x = k.x + 12 + Math.floor(i / k.rows) * k.col, y = k.y + 42 + (i % k.rows) * ROW
    if (it.role) out.push(frame({ x, y: y - 9, w: 30, h: 18 }, it.role, false, 5), icon(it.role, x + 9, y - 6, 12))
    if (it.kind) out.push(arrow([{ x, y }, { x: x + 34, y }], it.kind))
    if (it.bold) out.push(panel({ x, y: y - 9, w: 30, h: 18 }, T.canvas, T.ink).replace('rx="10"', 'rx="5" stroke-width="2.6"'))
    if (it.lab) out.push(text("↑", x + 3, y + 5, { weight: 700 }), text("↓", x + 17, y + 5, { weight: 700 }))
    out.push(text(it.text, x + 40, y + 4, { size: TAG }))
  })
  return out.join("")
}
function svg(f) {
  const out = f.stages.map(s => panel(s, T.cl_fill, T.cl_stroke))
  for (const e of f.arrows) out.push(`<g class="arrow ${e.kind}">${arrow(e.pts, e.kind)}</g>`)
  for (const s of f.stages) {
    out.push(`<circle cx="${num(s.tx + 9)}" cy="${num(s.y + 19)}" r="9" fill="${T.ink}"/>`,
      text(String(s.n), s.tx + 9 - width(String(s.n), TAG, 700) / 2, s.y + 23.5, { size: TAG, weight: 700, fill: T.canvas }), text(s.title, s.tx + 24, s.y + 24, { weight: 700, mono: true }), ...s.boxes.map(box))
  }
  for (const e of f.arrows) if (e.tag) out.push(`<rect x="${num(e.tag.x)}" y="${num(e.tag.y)}" width="${num(e.tag.width)}" height="${num(e.tag.height)}" rx="3" fill="${T.canvas}"/>`,
    text(e.label, e.tag.x + 4, e.tag.y + 13.5, { size: TAG }))
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 -2 ${num(f.w)} ${num(f.h)}" width="${num(f.w)}" height="${num(f.h)}" role="img" aria-label="${esc(D.title)}" font-family="${esc(SANS)}">${D.mark}<title>${esc(D.title)}</title><rect x="-2" y="-2" width="100%" height="100%" fill="${T.canvas}"/>${
    f.title.map((l, i) => text(l, 0, 20 + 26 * i, { size: 20, weight: 700, mono: true })).join("")}<g transform="translate(0 ${f.top})">${out.join("\n")}</g>${keySvg(f.key)}</svg>`
}
async function figure() {
  D = JSON.parse(document.getElementById("case").textContent); T = D.theme
  SANS = `'${T.sans}', '${T.mono}', Arial, sans-serif`; MONO = `'${T.mono}', Consolas, monospace`
  await Promise.all([[500, SANS], [700, SANS], [700, MONO]].map(([w, f]) => document.fonts.load(`${w} 14px ${f}`)))
  let best
  for (const max of [130, 150, 190]) for (const dir of ["DOWN", "RIGHT"]) for (const even of [true, false]) for (const seed of [1, 2, 3, 4]) {
    const f = compose(await layout(max, dir, seed, even)), score = f.pt + 0.3 * even - 0.3 * f.crossings - 0.4 * f.disorder - 3 * f.hits.length
    if (!best || score > best.score + 0.01) best = { ...f, score }
  }
  return { svg: svg(best), w: best.w, h: best.h, page: best.page, scale: best.scale, pt: best.pt, crossings: best.crossings, hits: best.hits }
}
async function run() {
  const out = await figure().catch(e => ({ error: String(e.message || e) }))
  document.head.remove()
  document.body.textContent = JSON.stringify(out)
}
