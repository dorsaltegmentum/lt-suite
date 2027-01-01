// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
// Layout and drawing for quick.py: measures the case in its own fonts, lays it out with elkjs several ways,
// keeps the drawing whose text is largest on A4, and leaves it in the page as JSON.
const FS = 14, LH = 18, TAG = 13, PAD = 9, BAND = 38, MARGIN = 12, ROW = 24, GAP = 7
const PAGES = { portrait: [538.6, 785.2], landscape: [785.2, 538.6] }   // A4 inside 10 mm margins, in pt
const MAX_SCALE = 0.86                                                  // body text stops growing at 12 pt
const KEY_ARROWS = { stim: "Causes or supports", req: "Is needed for", inh: "Blocks or reduces", excl: "Argues against" }
const KEY_DRUGS = { inh: "Treatment blocks or reduces this", stim: "Treatment restores or raises this", "out stim": "Leads to this treatment" }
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
// A stage of treatments alone leaves the graph and stands last on the page. Each step shows the letter of the drug that
// acts on it, so no line runs back across the page. A drug joined to another drug keeps its stage in the graph.
function setApart() {
  D.stages.forEach((s, i) => { s.n = i + 1 })
  const role = new Map(D.stages.flatMap(s => s.boxes.map(b => [b.id, b])))
  D.side = D.stages.filter(s => s.boxes.every(b => b.role === "tx"))
  const drugs = new Set(D.side.flatMap(s => s.boxes.map(b => b.id)))
  if (D.side.length === D.stages.length || D.arrows.some(e => drugs.has(e.a) && drugs.has(e.b))) { D.side = []; drugs.clear() }
  D.main = D.stages.filter(s => !D.side.includes(s))
  D.side.flatMap(s => s.boxes).forEach((b, i) => { b.letter = String.fromCharCode(65 + i) })
  D.lines = D.arrows.filter(e => !drugs.has(e.a) && !drugs.has(e.b))
  for (const e of D.arrows) {
    if (e.kind === "excl") role.get(e.b).against = true
    const [drug, step] = (drugs.has(e.a) ? [e.a, e.b] : [e.b, e.a]).map(id => role.get(id))
    if (drugs.has(drug.id)) (step.acts ||= []).push({ letter: drug.letter, kind: e.kind, out: drug.id === e.b, label: e.label, w: 47 + (e.label ? width(e.label, TAG) + 6 : 0) })
  }
}
// the narrowest box that needs no extra line, so lines come out even and no word is left alone
function sizeBox(b, max) {
  const weight = b.flags.includes("key") ? 700 : 500, flags = b.flags.filter(f => f !== "key").map(f => f.replace("_", " "))
  const tagWeight = flags.length ? 700 : 500, words = b.letter ? flags : [D.names[b.role], ...flags], lead = b.letter ? 24 : 0
  const tags = words.length ? wrap(words.join(" · "), 147, tagWeight, TAG) : []
  const acts = b.acts || [], tagWidth = Math.max(0, ...tags.map(l => (b.letter ? 0 : TAG + 5) + width(l, TAG, tagWeight)), ...acts.map(a => a.w))
  let w = Math.max(max, tagWidth)
  const k = wrap(b.text, w, weight).length
  while (w > 60 && wrap(b.text, w - 4, weight).length === k) w -= 4
  const lines = wrap(b.text, w, weight), why = b.why ? wrap(b.why, w, 500, TAG) : []
  const inner = Math.max(tagWidth, ...lines.map(l => width(l, FS, weight)), ...why.map(l => width(l, TAG)))
  const rows = []   // the drugs that act here, in as few rows as the box allows
  for (const a of acts) if (rows.length && rows.at(-1).reduce((n, q) => n + q.w + 6, a.w) <= inner) rows.at(-1).push(a); else rows.push([a])
  return { ...b, weight, lines, why, tags, tagWeight, rows, lead, w: Math.ceil(inner) + lead + 2 * PAD,
    h: 2 * PAD + LH * (tags.length + k + why.length) - 5 + (why.length ? GAP : 0) + (rows.length ? 26 * rows.length : 0) }
}
const sized = (s, max, even) => {
  const out = s.boxes.map(b => sizeBox(b, max)), w = Math.max(...out.map(b => b.w))
  return even ? out.map(b => ({ ...b, w })) : out
}
const headed = s => ({ ...s, tw: 24 + width(s.title, FS, 700, MONO) })
async function layout(max, dir, seed, even) {
  const ends = id => 16 * (1 + Math.max(D.lines.filter(e => e.a === id).length, D.lines.filter(e => e.b === id).length)), side = dir === "DOWN" ? "w" : "h"
  const stages = D.main.map(s => ({ ...headed(s), boxes: sized(s, max, even).map(b => ({ ...b, [side]: Math.max(b[side], ends(b.id)) })) }))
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
    edges: D.lines.map((e, i) => ({
      id: "arrow " + i, sources: [e.a], targets: [e.b],
      labels: e.label ? [{ text: e.label, width: width(e.label, TAG) + 8, height: 18, layoutOptions: { "elk.edgeLabels.inline": "true" } }] : [],
    })),
  })
  stages.forEach((s, i) => {
    Object.assign(s, rect(g.children[i]))
    s.boxes.forEach((b, j) => Object.assign(b, rect(g.children[i].children[j])))
  })
  const arrows = g.edges.map((e, i) => ({ ...D.lines[i], pts: straight(e.sections[0]), tag: e.labels?.[0] }))
  levelEnds(arrows)
  const fig = { stages, arrows, w: g.width, h: g.height, hits: [] }
  // a later stage above an earlier one in the same column reads in the wrong order
  fig.disorder = stages.filter((s, i) => stages.slice(0, i).some(e => e.x < s.x + s.w && s.x < e.x + e.w && s.y < e.y)).length
  fig.crossings = countCrossings(arrows)
  for (const e of arrows) for (const b of stages.flatMap(s => s.boxes))
    if (b.id !== e.a && b.id !== e.b && segments(e.pts).some(s => cuts(s, b))) fig.hits.push([e.line, `the arrow runs through ${b.id}`])
  return fig
}
// Panels side by side get one top and one bottom, panels above each other one left and one right edge.
// The treatments stand last: as a column on the right or as a row below.
function arrange(fig, max, column) {
  const f = { ...fig, hits: [...fig.hits], stages: fig.stages.map(s => ({ ...s })) }, main = f.stages
  const side = D.side.map(s => ({ ...headed(s), boxes: column ? sized(s, max, true) : s.boxes }))
  const tall = s => BAND + MARGIN + s.boxes.reduce((n, b) => n + b.h + 18, -18)
  if (column) f.h = Math.max(f.h, ...side.map(tall))
  const clear = (at, size) => main.every((s, i) => main.slice(i + 1).every(t => s[at] + s[size] <= t[at] || t[at] + t[size] <= s[at]))
  if (clear("x", "w")) for (const s of main) Object.assign(s, { y: 0, h: f.h })
  else if (clear("y", "h")) for (const s of main) Object.assign(s, { x: 0, w: f.w })
  for (const s of side) {
    const n = s.boxes.length
    if (column) {
      Object.assign(s, { x: f.w + 18, y: 0, w: Math.max(s.boxes[0].w, s.tw) + 2 * MARGIN, h: f.h })
      const free = f.h - tall(s), gap = 18 + (n > 1 ? Math.min(18, free / (n - 1)) : 0)
      let y = BAND + (f.h - BAND - MARGIN - s.boxes.reduce((t, b) => t + b.h + gap, -gap)) / 2
      for (const b of s.boxes) { b.x = s.x + MARGIN; b.y = y; y += b.h + gap }
      f.w = s.x + s.w
    } else {
      const w = (f.w - 2 * MARGIN - 18 * (n - 1)) / n
      if (w < 120 || s.tw + 2 * MARGIN > f.w) return null
      s.boxes = s.boxes.map((b, i) => ({ ...sizeBox(b, w - 24 - 2 * PAD), w, x: MARGIN + i * (w + 18), y: f.h + 18 + BAND }))
      const h = Math.max(...s.boxes.map(b => b.h))
      for (const b of s.boxes) b.h = h
      Object.assign(s, { x: 0, y: f.h + 18, w: f.w, h: BAND + h + MARGIN })
      f.h = s.y + s.h
    }
  }
  f.stages = [...main, ...side]
  for (const s of f.stages) placeTitle(s, f)
  return f
}
const rect = c => ({ x: c.x, y: c.y, w: c.width, h: c.height })
// elk leaves steps of a pixel or less where an arrow enters a stage: level them
function straight(s) {
  const p = [s.startPoint, ...(s.bendPoints || []), s.endPoint].map(q => ({ ...q }))
  for (let i = 1; i < p.length; i++)
    if (Math.abs(p[i].x - p[i - 1].x) < Math.abs(p[i].y - p[i - 1].y)) p[i].x = p[i - 1].x; else p[i].y = p[i - 1].y
  return corners(p)
}
const corners = p => p.filter((q, i) => !i || i === p.length - 1 || !["x", "y"].some(k => p[i - 1][k] === q[k] && q[k] === p[i + 1][k]))
// a small step before a head goes too, unless the head would then stand close to the end of another arrow
function levelEnds(arrows) {
  for (const e of arrows) {
    const [d, c, b, a] = e.pts.slice(-4)
    if (a) for (const k of ["x", "y"]) if (a[k] === b[k] && c[k] === d[k] && Math.abs(b[k] - c[k]) < 8 &&
      !arrows.some(o => o !== e && [o.pts[0], o.pts.at(-1)].some(q => Math.hypot(q.x - a.x, q.y - a.y) < 60 && Math.abs(q[k] - c[k]) < 15))) a[k] = b[k] = c[k]
    e.pts = corners(e.pts)
  }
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
  const on = new Set(D.stages.flatMap(s => s.boxes.map(b => b.role))), used = new Set(D.lines.map(e => e.kind))
  const acts = new Map(D.main.flatMap(s => s.boxes.flatMap(b => b.acts || [])).map(a => [(a.out ? "out " : "") + a.kind, a]))
  const items = [...Object.keys(D.names).filter(r => on.has(r)).map(r => ({ role: r, text: D.names[r] })),
    ...Object.keys(KEY_ARROWS).filter(k => used.has(k)).map(k => ({ kind: k, text: KEY_ARROWS[k] })),
    ...[...acts].map(([k, a]) => ({ act: { ...a, label: "", w: 47 }, text: KEY_DRUGS[k] || (a.out ? `${KEY_ARROWS[a.kind]} this treatment` : `Treatment: ${KEY_ARROWS[k].toLowerCase()}`) }))]
  if (D.stages.some(s => s.boxes.some(b => b.flags.includes("key")))) items.push({ bold: true, text: "Key step" })
  if (D.stages.some(s => s.boxes.some(b => /[↑↓]/.test(b.text)))) items.push({ lab: true, text: "Above or below normal" })
  const wide = i => (i.act ? 74 : 62) + width(i.text, TAG), sum = a => a.reduce((n, q) => n + q, 0)
  let rows = 0, cols
  do {   // the fewest rows whose columns fit
    cols = []; rows++
    for (let i = 0; i < items.length; i += rows) cols.push(Math.max(...items.slice(i, i + rows).map(wide)))
  } while (rows < items.length && sum(cols) + 60 > w)
  const gap = Math.max(0, (w - 60 - sum(cols)) / cols.length), at = cols.map((c, i) => sum(cols.slice(0, i)) + gap * i)
  return { items, at, rows, w: Math.max(w, sum(cols) + 60), h: rows * ROW + 12 }
}
// title on top, key below or beside, whichever leaves larger text, on the better of the two pages
function compose(fig) {
  let best
  for (const beside of [false, true]) {
    const k = key(beside ? 0 : Math.max(fig.w, 420)), word = Math.max(...D.title.split(" ").map(s => width(s, 20, 700, MONO)))
    const w = Math.max(word, beside ? fig.w + 20 + k.w : Math.max(fig.w, k.w))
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
  return `<rect x="${num(r.x)}" y="${num(r.y)}" width="${num(r.w)}" height="${num(r.h)}" rx="${w}" fill="${fill}" stroke="${stroke}" stroke-width="${bold ? 2.6 : 1.5}"${role === "anat" || r.against ? ' stroke-dasharray="6 3.5"' : ""}/>` }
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
const badge = (letter, x, y) => `<rect x="${num(x)}" y="${num(y)}" width="18" height="18" rx="4" fill="${T.roles.tx[1]}"/>${
  text(letter, x + 9 - width(letter, TAG, 700) / 2, y + 13.5, { size: TAG, weight: 700, fill: D.badge })}`
// "A -|" on a step: drug A blocks it; "-> A": the step leads to treatment A
function act(a, x, y) {
  return `<g class="act ${a.kind}"><rect x="${num(x)}" y="${num(y)}" width="${num(a.w)}" height="22" rx="6" fill="${T.canvas}" stroke="${T.roles.tx[1]}"/>${
    badge(a.letter, a.out ? x + 27 : x + 2, y + 2)}${arrow([{ x: x + (a.out ? 4 : 22), y: y + 11 }, { x: x + (a.out ? 26 : 45), y: y + 11 }], a.kind)}${
    a.label ? text(a.label, x + 47, y + 15.5, { size: TAG }) : ""}</g>`
}
function box(b) {
  const x = b.x + PAD + b.lead, out = [`<title>Source: ${esc(b.source)}</title>`, frame(b, b.role, b.weight === 700),
    b.letter ? badge(b.letter, b.x + PAD, b.y + PAD - 3) : icon(b.role, x - 1, b.y + PAD - 2, TAG + 2),
    ...b.tags.map((l, i) => text(l, b.letter ? x : x + TAG + 5, b.y + PAD + 10 + LH * i, { size: TAG, weight: b.tagWeight, fill: T.roles[b.role][2] }))]
  b.lines.forEach((l, i) => out.push(text(l, x, b.y + PAD + 10 + LH * (b.tags.length + i), { weight: b.weight, fill: T.roles[b.role][2] })))
  const y = b.y + PAD + 10 + LH * (b.tags.length + b.lines.length) + GAP   // the reason of a flag, under a thin rule
  if (b.why.length) out.push(`<path d="M${num(x)} ${num(y - 15)}H${num(b.x + b.w - PAD)}" stroke="${T.roles[b.role][1]}"/>`)
  b.why.forEach((l, i) => out.push(text(l, x, y + LH * i, { size: TAG, fill: T.roles[b.role][2] })))
  b.rows.forEach((row, i) => row.reduce((at, a) => { out.push(act(a, at, b.y + b.h - PAD + 4 - 26 * (b.rows.length - i))); return at + a.w + 6 }, x))
  return `<g class="box">${out.join("")}</g>`
}
function keySvg(k) {
  const out = [panel(k, T.key_fill, T.key_stroke), text("KEY", k.x + 12, k.y + 23, { weight: 700, mono: true })]
  k.items.forEach((it, i) => {
    const x = k.x + 56 + k.at[Math.floor(i / k.rows)], y = k.y + 18 + (i % k.rows) * ROW
    if (it.role) out.push(frame({ x, y: y - 9, w: 30, h: 18 }, it.role, false, 5), icon(it.role, x + 9, y - 6, 12))
    if (it.kind) out.push(arrow([{ x, y }, { x: x + 34, y }], it.kind))
    if (it.act) out.push(act(it.act, x, y - 11))
    if (it.bold) out.push(panel({ x, y: y - 9, w: 30, h: 18 }, T.canvas, T.ink).replace('rx="10"', 'rx="5" stroke-width="2.6"'))
    if (it.lab) out.push(text("↑", x + 3, y + 5, { weight: 700 }), text("↓", x + 17, y + 5, { weight: 700 }))
    out.push(text(it.text, x + (it.act ? 54 : 40), y + 4, { size: TAG }))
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
  setApart()
  let best
  for (const max of [130, 150, 190]) for (const dir of ["DOWN", "RIGHT"]) for (const even of [true, false]) for (const seed of [1, 2, 3, 4]) {
    const graph = await layout(max, dir, seed, even)
    for (const column of D.side.length ? [true, false] : [true]) {
      const placed = arrange(graph, max, column)
      if (!placed) continue
      const f = compose(placed), score = f.pt + 0.3 * even - 0.3 * f.crossings - 0.4 * f.disorder - 3 * f.hits.length
      if (!best || score > best.score + 0.01) best = { ...f, score }
    }
  }
  return { svg: svg(best), w: best.w, h: best.h, page: best.page, scale: best.scale, pt: best.pt, crossings: best.crossings, hits: best.hits }
}
async function run() {
  const out = await figure().catch(e => ({ error: String(e.message || e) }))
  document.head.remove()
  document.body.textContent = JSON.stringify(out)
}
