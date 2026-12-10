import './style.css'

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
