// The curtain between pieces: the title of what is coming, the progress of its first blocks, the button that
// starts it when the browser wants a click first, and whatever went wrong. One for the app; pieces come and go
// behind it.
import { PLAY_ICON } from "./hud";

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

export class LoadingView {
  private el = el("div", "loading gone");
  private title = el("div", "load-title");
  private by = el("div", "load-by");
  private sub = el("div", "load-sub");
  private fill = el("div", "load-fill");
  private text = el("div", "load-text");
  private gate = el("button", "gate");
  private back = el("button", "load-back", "Back to the library");
  private onEnter: (() => void) | null = null;

  constructor(root: HTMLElement, onBack: () => void) {
    const box = el("div", "load-box");
    const bar = el("div", "load-bar");
    bar.append(this.fill);
    this.gate.hidden = true;
    this.back.hidden = true;
    this.gate.onclick = () => {
      this.gate.hidden = true;
      this.onEnter?.();
    };
    this.back.onclick = onBack;
    box.append(this.title, this.by, this.sub, bar, this.text, this.gate, this.back);
    this.el.append(box);
    root.append(this.el);
  }

  /** The curtain falls: a piece is on its way. `by` is the composer, `part` the movement. */
  show(title: string, by: string, part: string): void {
    this.title.textContent = title.toUpperCase();
    this.title.classList.toggle("long", title.length > 16);
    this.by.textContent = [by, part].filter(Boolean).join(" · ");
    this.sub.textContent = "the orchestra takes its seats";
    this.fill.style.width = "0";
    this.text.textContent = "";
    this.el.classList.remove("failed", "gone");
    this.gate.hidden = true;
    this.back.hidden = true;
  }

  progress(loaded: number, total: number, label: string): void {
    this.fill.style.width = `${(100 * loaded) / total}%`;
    this.text.textContent = loaded < total ? `${loaded} / ${total} · ${label}` : "ready";
  }

  /** Everything is decoded; the browser wants a click before sound: offer it. */
  ready(room: string, onEnter: () => void): void {
    this.onEnter = onEnter;
    this.fill.style.width = "100%";
    this.text.textContent = "All seated. Press play (or the space bar).";
    this.gate.innerHTML = `${PLAY_ICON}<span>Enter ${room}</span>`;
    this.gate.hidden = false;
    this.gate.focus();
  }

  /** Is the start button up (a key press may stand in for the click)? */
  get waiting(): boolean {
    return !this.el.classList.contains("gone") && !this.gate.hidden;
  }

  enter(): void {
    if (this.waiting) this.gate.click();
  }

  hide(): void {
    this.el.classList.add("gone");
    this.gate.hidden = true;
  }

  get shown(): boolean {
    return !this.el.classList.contains("gone");
  }

  /** Something went wrong; `canGoBack`: there is a library to return to. */
  fail(what: string, detail: string, hint = "", canGoBack = true): void {
    this.el.classList.remove("gone");
    this.el.classList.add("failed");
    this.sub.textContent = what;
    this.text.replaceChildren();
    if (hint) this.text.append(el("code", "load-hint", hint));
    this.text.append(el("small", "load-detail", detail));
    this.gate.hidden = true;
    this.back.hidden = !canGoBack;
  }
}
