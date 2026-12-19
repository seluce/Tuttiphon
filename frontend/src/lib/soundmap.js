// Sound map (pages/SoundMap.svelte): colours of the music worlds, finding the dot under the finger, the drawn line
// around a part of the map. Map units 0 … scale (the server's soundmap.SCALE).

/** n distinct colours – the music worlds in their order (hue in steps of the golden angle, two lightnesses). */
export function palette(n, light) {
  return Array.from({ length: n }, (_, i) => {
    const hue = Math.round((i * 137.508 + 12) % 360)
    const sat = i % 3 === 2 ? 58 : 76
    const lum = light ? (i % 2 ? 36 : 44) : (i % 2 ? 58 : 67)
    return `hsl(${hue} ${sat}% ${lum}%)`
  })
}

/** Is the background light? (from the page's --bg) */
export function lightTheme() {
  const bg = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()
  const m = /^#?([0-9a-f]{6})$/i.exec(bg)
  if (!m) return false
  const v = parseInt(m[1], 16)
  return (0.299 * (v >> 16) + 0.587 * ((v >> 8) & 255) + 0.114 * (v & 255)) > 140
}

/** Buckets of the dots for finding the one under the finger: cells × cells squares over the map. */
export function buckets(xs, ys, scale, cells = 128) {
  const size = scale / cells
  const cellOf = (x, y) => Math.min(cells - 1, Math.floor(y / size)) * cells + Math.min(cells - 1, Math.floor(x / size))
  const count = new Int32Array(cells * cells + 1)
  for (let i = 0; i < xs.length; i++) count[cellOf(xs[i], ys[i]) + 1]++
  for (let c = 1; c < count.length; c++) count[c] += count[c - 1]
  const items = new Int32Array(xs.length)
  const fill = count.slice(0, -1)
  for (let i = 0; i < xs.length; i++) items[fill[cellOf(xs[i], ys[i])]++] = i
  return { cells, size, start: count, items }
}

/** The dot closest to (x, y) within r (map units), or -1. skip(i): dots that do not count (faint ones). */
export function nearest(b, xs, ys, x, y, r, skip = null) {
  const { cells, size, start, items } = b
  const c0 = Math.max(0, Math.floor((x - r) / size)), c1 = Math.min(cells - 1, Math.floor((x + r) / size))
  const r0 = Math.max(0, Math.floor((y - r) / size)), r1 = Math.min(cells - 1, Math.floor((y + r) / size))
  let best = -1, bd = r * r
  for (let row = r0; row <= r1; row++) {
    for (let col = c0; col <= c1; col++) {
      const cell = row * cells + col
      for (let k = start[cell]; k < start[cell + 1]; k++) {
        const i = items[k]
        if (skip && skip(i)) continue
        const d = (xs[i] - x) ** 2 + (ys[i] - y) ** 2
        if (d <= bd) { bd = d; best = i }
      }
    }
  }
  return best
}

/** The dots inside the line [[x, y] …] (map units, closed by itself) – ray casting, with its bounding box first. */
export function inside(line, xs, ys) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
  for (const [x, y] of line) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y) }
  const out = []
  for (let i = 0; i < xs.length; i++) {
    const px = xs[i], py = ys[i]
    if (px < x0 || px > x1 || py < y0 || py > y1) continue
    let hit = false
    for (let a = 0, b = line.length - 1; a < line.length; b = a++) {
      const [ax, ay] = line[a], [bx, by] = line[b]
      if ((ay > py) !== (by > py) && px < ((bx - ax) * (py - ay)) / (by - ay) + ax) hit = !hit
    }
    if (hit) out.push(i)
  }
  return out
}
