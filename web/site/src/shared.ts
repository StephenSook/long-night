import './styles/base.css'

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  const element = document.getElementById(id)
  if (!element) throw new Error(`Missing element ${id}`)
  return element as T
}

export function node<K extends keyof HTMLElementTagNameMap>(tag: K, content: string, className?: string) {
  const element = document.createElement(tag)
  element.textContent = content
  if (className) element.className = className
  return element
}

type Shape = [tag: string, attributes: Record<string, string | number>]

/** Build a small decorative SVG from a list of shapes. */
export function drawing(viewBox: string, shapes: Shape[]): SVGSVGElement {
  const space = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(space, 'svg')
  svg.setAttribute('viewBox', viewBox)
  svg.setAttribute('aria-hidden', 'true')
  svg.setAttribute('focusable', 'false')
  for (const [tag, attributes] of shapes) {
    const shape = document.createElementNS(space, tag)
    for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, String(value))
    svg.append(shape)
  }
  return svg
}
