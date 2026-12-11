import type { RunCase } from '../evidence'
import { drawing } from '../shared'

const ink = '#0b0e1a'
const line = { stroke: ink, 'stroke-width': 4, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }

/** A table of alarm slots. Every slot is taken and the last one has no room. */
function tableArt(): SVGSVGElement {
  const shapes: Parameters<typeof drawing>[1] = []
  for (let row = 0; row < 3; row++) {
    for (let column = 0; column < 6; column++) {
      const last = row === 2 && column === 5
      shapes.push(['rect', {
        x: 12 + column * 32, y: 10 + row * 32, width: 26, height: 26, rx: 5,
        fill: last ? '#ff5a4e' : row * 6 + column < 13 ? '#f2a541' : '#f5ecd7', ...line,
      }])
    }
  }
  shapes.push(['path', { d: 'M179 81l12 12m0-12l-12 12', fill: 'none', ...line }])
  return drawing('0 0 210 110', shapes)
}

/** A counter dial. The needle passes the top and lands on the minus side. */
function wrapArt(): SVGSVGElement {
  return drawing('0 0 210 110', [
    ['circle', { cx: 105, cy: 60, r: 44, fill: '#f5ecd7', ...line, 'stroke-width': 5 }],
    ['path', { d: 'M105 16v16M61 60h10M139 60h10M74 29l7 7M136 29l-7 7', fill: 'none', ...line }],
    ['path', { d: 'M78 52h14m-7-7v14', fill: 'none', ...line }],
    ['path', { d: 'M119 52h14', fill: 'none', ...line, stroke: '#c8231b' }],
    ['path', { d: 'M105 60l13-30', fill: 'none', ...line, stroke: '#c8231b', 'stroke-width': 6 }],
    ['circle', { cx: 105, cy: 60, r: 7, fill: ink }],
    ['path', { d: 'M40 84A70 70 0 0 1 150 8', fill: 'none', ...line, 'stroke-dasharray': '2 10' }],
    ['path', { d: 'M150 8l-14 0m14 0l-4 13', fill: 'none', ...line }],
  ])
}

/** A full table where every slot was handed back. */
function fixedArt(): SVGSVGElement {
  return drawing('0 0 210 110', [
    ['circle', { cx: 105, cy: 56, r: 40, fill: '#f5ecd7', ...line, 'stroke-width': 5 }],
    ['path', { d: 'M86 57l14 14 26-30', fill: 'none', ...line, 'stroke-width': 7 }],
  ])
}

export function defectArt(kind: RunCase): SVGSVGElement {
  return kind === 'table' ? tableArt() : kind === 'wrap' ? wrapArt() : fixedArt()
}
