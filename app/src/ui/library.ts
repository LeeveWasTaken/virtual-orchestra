// The library screen: every piece as a card (title, composer, kind, length, movements), filtered by Originals /
// Classics / Mine. A click on a card plays the piece from its first movement, a click on a movement starts there.
// It lies over the stage: music that plays goes on while one browses, and the piece that plays is marked.
import { FILTERS, KIND_LABEL, type LibraryEntry, type LibraryFilter, countByFilter, factsLabel, filterPieces, lengthLabel } from "../core/library";

export interface LibraryActions {
  open(id: string, unit: number): void;
  close(): void; // back to the piece that is loaded
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

const PLAY = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z" fill="currentColor"/></svg>`;

export class LibraryView {
  private el = el("section", "library");
  private tabs = el("nav", "lib-filters");
  private grid = el("div", "lib-grid");
  private notice = el("div", "lib-notice");
  private back = el("button", "lib-back");
  private pieces: LibraryEntry[] = [];
  private filter: LibraryFilter = "all";
  private current: { id: string; unit: number } | null = null;

  constructor(root: HTMLElement, private act: LibraryActions) {
    this.el.hidden = true;
    this.el.setAttribute("aria-label", "Library");
    const top = el("header", "lib-top");
    const brand = el("div", "lib-brand");
    brand.append(el("h1", "lib-title", "THE ORCHESTRA"), el("div", "lib-sub", "a library of pieces, played by a virtual orchestra"));
    this.tabs.setAttribute("role", "tablist");
    this.back.hidden = true;
    this.back.onclick = () => this.act.close();
    top.append(brand, this.tabs, this.back);
    this.notice.hidden = true;
    this.el.append(top, this.notice, this.grid);
    root.append(this.el);
  }

  get visible(): boolean {
    return !this.el.hidden;
  }

  show(): void {
    this.el.hidden = false;
    document.body.classList.add("in-library");
    this.render();
  }

  hide(): void {
    this.el.hidden = true;
    document.body.classList.remove("in-library");
  }

  setPieces(list: LibraryEntry[]): void {
    this.pieces = list;
    if (this.visible) this.render();
  }

  setFilter(filter: LibraryFilter): void {
    this.filter = filter;
    if (this.visible) this.render();
  }

  get activeFilter(): LibraryFilter {
    return this.filter;
  }

  /** The piece and movement that is loaded (its card is marked and the way back to it offered), or none. */
  setCurrent(current: { id: string; unit: number } | null): void {
    this.current = current;
    if (this.visible) this.render();
  }

  /** A line above the cards (a piece the address asked for and the library does not have). */
  setNotice(text: string | null): void {
    this.notice.hidden = !text;
    this.notice.textContent = text ?? "";
  }

  private render(): void {
    const counts = countByFilter(this.pieces);
    this.tabs.replaceChildren(...FILTERS.map((f) => {
      const b = el("button", f.id === this.filter ? "lib-filter on" : "lib-filter");
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(f.id === this.filter));
      b.dataset.filter = f.id;
      b.append(el("span", "lib-filter-name", f.label), el("span", "lib-filter-count", String(counts[f.id])));
      b.onclick = () => this.setFilter(f.id);
      return b;
    }));
    const now = this.current ? this.pieces.find((p) => p.id === this.current!.id) : undefined;
    this.back.hidden = !now;
    if (now) {
      this.back.replaceChildren(el("span", "lib-back-label", "Back to"), el("span", "lib-back-title", now.title));
      this.back.title = "Back to the stage (Esc)";
    }
    const shown = filterPieces(this.pieces, this.filter);
    if (!shown.length) {
      this.grid.replaceChildren(el("div", "lib-empty", FILTERS.find((f) => f.id === this.filter)!.empty));
      return;
    }
    this.grid.replaceChildren(...shown.map((p) => this.card(p)));
  }

  private card(p: LibraryEntry): HTMLElement {
    const here = this.current?.id === p.id;
    const card = el("article", `card kind-${p.kind}${here ? " current" : ""}${p.pathV2 ? "" : " unavailable"}`);
    card.dataset.piece = p.id;
    card.setAttribute("aria-label", p.title);
    const top = el("span", "card-top");
    top.append(el("span", "card-kind", KIND_LABEL[p.kind]), el("span", "card-facts", factsLabel(p)));
    const title = el("span", "card-title", p.title);
    const play = (unit: number) => (here && this.current!.unit === unit ? this.act.close() : this.act.open(p.id, unit));
    // the card's main button: play from the start (or return to it, if it is the one playing)
    const main = el("button", "card-main");
    main.append(top, title);
    if (p.subtitle) main.append(el("span", "card-sub", p.subtitle));
    if (p.composer) main.append(el("span", "card-composer", p.composer));
    main.disabled = !p.pathV2;
    main.onclick = () => (here ? this.act.close() : this.act.open(p.id, 0));
    card.append(main);
    if (!p.pathV2) {
      card.append(el("div", "card-note", "not exported for the app yet"));
      return card;
    }
    const list = el("ol", "card-units");
    p.units.forEach((u, i) => {
      const row = el("li", "");
      const b = el("button", here && this.current!.unit === i ? "unit now" : "unit");
      const icon = el("span", "unit-play");
      icon.innerHTML = PLAY;
      const single = p.units.length === 1;
      b.append(icon, el("span", "unit-title", single ? (here ? "Now playing" : p.loop ? "Play the loop" : "Play") : u.title), el("span", "unit-len", lengthLabel(u.length)));
      b.title = here && this.current!.unit === i ? "Back to the stage" : single ? `Play ${p.title}` : `Play from ${u.title}`;
      b.onclick = () => play(i);
      row.append(b);
      list.append(row);
    });
    card.append(list);
    if (here) card.append(el("div", "card-now", "on stage"));
    return card;
  }
}
